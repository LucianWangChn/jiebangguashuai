// failure_router.cj —— FailureRouter（agent.failure 包）
//
// 区分四类失败处置（ARCHITECTURE.md「Failure Router / Replanner」）：
//   Retry           —— 可重试：复用原 request_id（幂等保证，契约 14.1）
//   Degrade         —— 降级：换一条安全路径（先切 REMOTE / 回读确认 / 不依赖陈旧事实）
//   EscalateToHuman —— 需人工介入：无法确认、设备离线、重试耗尽
//   Abort           —— 不可恢复：永久性错误、规则违规、禁止自治
//
// 绝对规则映射：
//   - 命令超时 5s → UNKNOWN：不得推断成功/失败 → Degrade（经 get_state 回读确认），
//     不盲目重试（契约 13.1 / 14.2）；
//   - STALE/OFFLINE 不得做自治决策：自治上下文（模糊需求/事件）→ Abort（拒绝行动）；
//     明确指令 → Degrade（不依赖陈旧事实）或 EscalateToHuman（设备离线无法执行）；
//   - AUTO 下 set_light 被拒（MODE_CONFLICT）→ Degrade（先切 REMOTE 再重发）。
//     注意：MODE_CONFLICT 是设备确定性拒绝（命令未执行），重发属新命令，使用新
//     request_id；只有结果未知/瞬态失败（UNKNOWN、ROUTING_ERROR、ACTUATOR_ERROR）
//     才 Retry 并复用原 request_id。

package agent.failure

import agent.contract.*
import std.collection.*

/// 失败处置动作。
public enum FailureAction <: ToString {
    | Retry
    | Degrade
    | EscalateToHuman
    | Abort

    public func toString(): String {
        match (this) {
            case FailureAction.Retry => "Retry"
            case FailureAction.Degrade => "Degrade"
            case FailureAction.EscalateToHuman => "EscalateToHuman"
            case FailureAction.Abort => "Abort"
        }
    }

    public static func fromString(s: String): Option<FailureAction> {
        match (s) {
            case "Retry" => Some(FailureAction.Retry)
            case "Degrade" => Some(FailureAction.Degrade)
            case "EscalateToHuman" => Some(FailureAction.EscalateToHuman)
            case "Abort" => Some(FailureAction.Abort)
            case _ => None
        }
    }

    public operator func ==(right: FailureAction): Bool {
        return this.toString() == right.toString()
    }
}

/// 路由结论：动作 + 理由。
public struct FailureRoute {
    public let action: FailureAction
    public let reason: String

    public init(action: FailureAction, reason: String) {
        this.action = action
        this.reason = reason
    }

    public func describe(): String {
        return "[" + action.toString() + "] " + reason
    }
}

/// 失败路由器：按 结果(status/错误码) + 步骤 + 已尝试次数 + 是否自治上下文 分类。
public class FailureRouter {
    /// Retry 上限：1 次初始尝试 + 1 次重试。
    public static let MAX_ATTEMPTS: Int64 = 2

    public init() {}

    /// 路由一条非 SUCCESS 的工具结果。
    /// @param step        失败步骤名（get_state / set_light / set_control_mode / verify）
    /// @param attempts    该步骤已尝试次数（0 起，调用方维护）
    /// @param autonomous  是否为自治决策上下文（FuzzyRequest / AutonomousEvent）
    public func route(
        result: ToolExecutionResult,
        step: String,
        attempts: Int64,
        autonomous: Bool
    ): FailureRoute {
        match (result) {
            case ToolExecutionResult.Unknown(_) =>
                // 绝对规则：超时 UNKNOWN 不得推断成功/失败 → 回读确认（Degrade），不盲目重试
                return FailureRoute(FailureAction.Degrade,
                    "命令 '${step}' 结果 UNKNOWN（RESULT_TIMEOUT）：不得推断成功/失败；通过 get_state 重新确认")
            case ToolExecutionResult.Success(_) =>
                return FailureRoute(FailureAction.Abort, "internal: success should not be routed as failure")
            case ToolExecutionResult.Failed(f) =>
                match (f.error) {
                    case ToolFailedError.Tool(te) =>
                        match (te.code) {
                            case ToolErrorCode.STALE_STATE =>
                                if (autonomous) {
                                    return FailureRoute(FailureAction.Abort,
                                        "状态 STALE：不得用陈旧事实做自治决策")
                                }
                                return FailureRoute(FailureAction.Degrade,
                                    "状态 STALE：明确指令不依赖陈旧事实，按命令前置条件降级执行")
                            case ToolErrorCode.DEVICE_OFFLINE =>
                                if (autonomous) {
                                    return FailureRoute(FailureAction.Abort,
                                        "设备 OFFLINE：不做自治决策")
                                }
                                return FailureRoute(FailureAction.EscalateToHuman,
                                    "设备 OFFLINE：无法执行命令，需人工确认")
                            case ToolErrorCode.ROUTING_ERROR =>
                                // 瞬态路由错误：命令可能已发出 → 复用原 request_id 重试
                                return FailureRoute(FailureAction.Retry,
                                    "路由错误（瞬态）：复用原 request_id 重试")
                        }
                    case ToolFailedError.Device(de) =>
                        match (de.code) {
                            case DeviceErrorCode.MODE_CONFLICT =>
                                return FailureRoute(FailureAction.Degrade,
                                    "AUTO 模式下 set_light 被拒（MODE_CONFLICT）：先切 REMOTE 再重发（新 request_id）")
                            case DeviceErrorCode.ACTUATOR_ERROR =>
                                if (attempts + 1 < FailureRouter.MAX_ATTEMPTS) {
                                    return FailureRoute(FailureAction.Retry,
                                        "执行器错误（可能瞬态）：复用原 request_id 重试")
                                }
                                return FailureRoute(FailureAction.EscalateToHuman,
                                    "执行器错误且重试耗尽：需人工介入")
                            case DeviceErrorCode.REQUEST_ID_CONFLICT =>
                                return FailureRoute(FailureAction.Abort,
                                    "request_id 冲突：同一 id 已被不同命令内容使用（实现/调用错误）")
                            case DeviceErrorCode.INVALID_ARGUMENT =>
                                return FailureRoute(FailureAction.Abort, "参数非法（永久性错误）：中止")
                            case DeviceErrorCode.UNKNOWN_DEVICE =>
                                return FailureRoute(FailureAction.Abort, "未知设备（永久性错误）：中止")
                            case DeviceErrorCode.UNSUPPORTED_COMMAND =>
                                return FailureRoute(FailureAction.Abort, "不支持的命令（永久性错误）：中止")
                        }
                }
        }
    }
}
