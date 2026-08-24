// task_planner.cj —— TaskPlanner / TaskGraph / ExecutionContext（agent.planner 包）
//
// 职责：
//   1. plan()：按输入类型生成 TaskGraph（依赖、检查点、失败边界）；
//   2. execute()：按拓扑序执行步骤，遇终态（完成/澄清/升级/中止/无动作）即停；
//   3. 执行期强制绝对规则：
//        - STALE/OFFLINE 状态不得做自治决策（模糊需求→升级人工；事件→跳过）；
//        - 命令超时 5s → UNKNOWN：不推断成败，由 verify 经 get_state 回读确认；
//        - Retry 必须复用原 request_id（FailureRouter.Retry 分支）；
//        - AUTO 模式下不得 set_light（必须已确认 REMOTE，双重校验）。
//
// 三种场景图（契约第 18 节）：
//   A 明确灯控：get_state → ensure_remote → set_light → verify
//   A2 明确模式：get_state → set_control_mode → verify_control_mode
//   B 模糊需求：get_state(新鲜) → decide_brightness → ensure_remote → set_light → verify
//   C 事件驱动：check_authorization → get_state(新鲜) → decide_motion → ensure_remote → set_light → verify
// 决策步骤输出 ctx.target；无目标时后续步骤自动跳过（图结构对三条路径统一）。

package agent.planner

import agent.contract.*
import agent.failure.*
import agent.internal.*
import agent.memory.*
import agent.tool.*
import std.collection.*
import std.random.*
import std.sync.*
import std.time.*

/// Product Agent 与 TaskPlanner 共用的显式动作白名单。
///
/// 只有这里能够精确解析的文本才能进入有副作用的任务图；否定句、疑问句和
/// 未注册措辞一律返回 None，调用方必须 fail closed，绝不能猜测为 ON。
public enum ExplicitDeviceAction {
    | Light(Power)
    | ControlModeAction(ControlMode)
}

public class ExplicitCommandParser {
    public static func parse(text: String): Option<ExplicitDeviceAction> {
        let normalized = text.trimAscii()
        if (hasNegation(normalized) || isQuestion(normalized)) {
            return None
        }
        if (equalsAny(normalized, [
            "开灯", "打开灯", "把灯打开", "开启灯", "把灯开启", "点亮灯",
            "请开灯", "请打开灯", "请把灯打开", "open-light"
        ])) {
            return Some(ExplicitDeviceAction.Light(Power.ON))
        }
        if (equalsAny(normalized, [
            "关灯", "关掉灯", "把灯关掉", "关闭灯", "把灯关闭",
            "请关灯", "请关掉灯", "请把灯关掉", "close-light"
        ])) {
            return Some(ExplicitDeviceAction.Light(Power.OFF))
        }
        if (equalsAny(normalized, [
            "将灯光控制模式切换为 AUTO", "将灯光控制模式切换为AUTO",
            "切换到 AUTO 模式", "切换到AUTO模式", "设置为 AUTO 模式", "设置为AUTO模式"
        ])) {
            return Some(ExplicitDeviceAction.ControlModeAction(ControlMode.AUTO))
        }
        if (equalsAny(normalized, [
            "将灯光控制模式切换为 REMOTE", "将灯光控制模式切换为REMOTE",
            "切换到 REMOTE 模式", "切换到REMOTE模式", "设置为 REMOTE 模式", "设置为REMOTE模式"
        ])) {
            return Some(ExplicitDeviceAction.ControlModeAction(ControlMode.REMOTE))
        }
        return None
    }

    public static func hasNegation(text: String): Bool {
        return containsAny(text, ["不要", "别", "不许", "不准", "不必", "不用", "禁止", "莫"])
    }

    public static func isQuestion(text: String): Bool {
        return containsAny(text, ["吗", "么", "是否", "是不是", "有没有", "？", "?"])
    }

    private static func equalsAny(text: String, candidates: Array<String>): Bool {
        for (candidate in candidates) {
            if (text == candidate) {
                return true
            }
        }
        return false
    }

    private static func containsAny(text: String, keywords: Array<String>): Bool {
        for (keyword in keywords) {
            if (text.contains(keyword)) {
                return true
            }
        }
        return false
    }
}

/// 任务步骤类型。
public enum TaskStepKind <: ToString {
    | GetState
    | CheckAuthorization
    | DecideBrightness
    | DecideMotion
    | EnsureRemote
    | SetLight
    | VerifyLight
    | SetControlMode
    | VerifyControlMode

    public func toString(): String {
        match (this) {
            case TaskStepKind.GetState => "GetState"
            case TaskStepKind.CheckAuthorization => "CheckAuthorization"
            case TaskStepKind.DecideBrightness => "DecideBrightness"
            case TaskStepKind.DecideMotion => "DecideMotion"
            case TaskStepKind.EnsureRemote => "EnsureRemote"
            case TaskStepKind.SetLight => "SetLight"
            case TaskStepKind.VerifyLight => "VerifyLight"
            case TaskStepKind.SetControlMode => "SetControlMode"
            case TaskStepKind.VerifyControlMode => "VerifyControlMode"
        }
    }
}

/// 任务步骤：id + 类型 + 依赖 + 描述。
public struct TaskStep {
    public let id: String
    public let kind: TaskStepKind
    public let depends_on: Array<String>
    public let description: String

    public init(id: String, kind: TaskStepKind, depends_on: Array<String>, description: String) {
        this.id = id
        this.kind = kind
        this.depends_on = depends_on
        this.description = description
    }
}

/// TaskGraph：有依赖的任务步骤图（顺序由 execute 按拓扑序推进）。
public class TaskGraph {
    public let steps: ArrayList<TaskStep> = ArrayList<TaskStep>()

    public init() {}

    public func add(id: String, kind: TaskStepKind, depends_on: Array<String>, description: String): Unit {
        steps.add(TaskStep(id, kind, depends_on, description))
    }

    public func size(): Int64 {
        return steps.size
    }

    public func step(id: String): Option<TaskStep> {
        for (s in steps) {
            if (s.id == id) {
                return Some(s)
            }
        }
        return None
    }

    public func describe(): String {
        var out = ""
        for (s in steps) {
            out += s.id + "(" + s.kind.toString() + ")[deps:" + s.depends_on.size.toString() + "] "
        }
        return out
    }
}

/// 运行结果：图执行终态。
public enum RunOutcome <: ToString {
    | Pending
    | Completed
    | CompletedWithWarning(String)
    | NoOp(String)
    | Clarified(String)
    | Escalated(String)
    | Aborted(String)

    public func toString(): String {
        match (this) {
            case RunOutcome.Pending => "Pending"
            case RunOutcome.Completed => "Completed"
            case RunOutcome.CompletedWithWarning(_) => "CompletedWithWarning"
            case RunOutcome.NoOp(_) => "NoOp"
            case RunOutcome.Clarified(_) => "Clarified"
            case RunOutcome.Escalated(_) => "Escalated"
            case RunOutcome.Aborted(_) => "Aborted"
        }
    }

    public func detail(): String {
        match (this) {
            case RunOutcome.Pending => ""
            case RunOutcome.Completed => ""
            case RunOutcome.CompletedWithWarning(m) => m
            case RunOutcome.NoOp(m) => m
            case RunOutcome.Clarified(m) => m
            case RunOutcome.Escalated(m) => m
            case RunOutcome.Aborted(m) => m
        }
    }

    public func describe(): String {
        if (this == RunOutcome.Completed || this == RunOutcome.Pending) {
            return toString()
        }
        return toString() + ": " + detail()
    }

    public operator func ==(right: RunOutcome): Bool {
        return this.toString() == right.toString()
    }
}

/// 请求号生成：随机进程/会话片段 + 实例序号 + 实例内计数。
/// 随机片段降低跨进程碰撞风险，实例序号保证同一进程内不同生成器首个 ID 不重复。
/// Retry 复用由调用方保存的 ctx.request_id 保证（绝对规则），与生成器无关。
public class RequestIds {
    private static let instanceMutex: Mutex = Mutex()
    private static var instanceCounter: Int64 = 0
    private let mutex: Mutex = Mutex()
    private let session: String
    private var counter: Int64 = 0

    public init() {
        var instance: Int64 = 0
        RequestIds.instanceMutex.lock()
        try {
            RequestIds.instanceCounter += 1
            instance = RequestIds.instanceCounter
        } finally {
            RequestIds.instanceMutex.unlock()
        }
        session = randomToken(12) + "-" + instance.toString()
    }

    public func next(prefix: String): String {
        mutex.lock()
        try {
            counter += 1
            return prefix + "-" + session + "-" + counter.toString()
        } finally {
            mutex.unlock()
        }
    }

    private static func randomToken(size: Int64): String {
        let chars: Array<Rune> = [
            r'A', r'B', r'C', r'D', r'E', r'F', r'G', r'H', r'I', r'J', r'K', r'L', r'M',
            r'N', r'P', r'Q', r'R', r'S', r'T', r'U', r'V', r'W', r'X', r'Y', r'Z',
            r'a', r'b', r'c', r'd', r'e', r'f', r'g', r'h', r'i', r'j', r'k', r'm', r'n',
            r'p', r'q', r'r', r's', r't', r'u', r'v', r'w', r'x', r'y', r'z',
            r'2', r'3', r'4', r'5', r'6', r'7', r'8', r'9'
        ]
        let random = Random()
        let output = StringBuilder()
        for (_ in 0..size) {
            output.append(chars[random.nextInt64(chars.size)])
        }
        return output.toString()
    }
}

/// 执行上下文：一次任务图运行的共享状态。
public class ExecutionContext {
    public let input: InputClass
    public let device_id: String
    public let registry: ToolRegistry
    public let memory: MemoryPipeline
    public let router: FailureRouter
    public let policy: AutonomyPolicy
    public let ids: RequestIds
    public let scope: String
    public let start: MonoTime

    public var snapshot: Option<DeviceSnapshot> = None
    public var target: Option<Power> = None
    public var target_mode: Option<ControlMode> = None
    public var request_id: String = ""
    public var unknown_occurred: Bool = false
    public var remote_confirmed: Bool = false
    public var outcome: RunOutcome = RunOutcome.Pending
    public var trace: ArrayList<String> = ArrayList<String>()

    public init(
        input: InputClass,
        device_id: String,
        registry: ToolRegistry,
        memory: MemoryPipeline,
        router: FailureRouter,
        policy: AutonomyPolicy,
        ids: RequestIds
    ) {
        this.input = input
        this.device_id = device_id
        this.registry = registry
        this.memory = memory
        this.router = router
        this.policy = policy
        this.ids = ids
        scope = "device:" + device_id
        start = MonoTime.now()
    }

    public func log(line: String): Unit {
        trace.add(line)
    }

    public func record(source: String, evidence: EvidenceLevel, detail: String): Unit {
        memory.record(SemanticEvent(nowMs(), source, scope, evidence, detail))
    }

    public func isTerminal(): Bool {
        return !(outcome == RunOutcome.Pending)
    }

    public func autonomous(): Bool {
        return !(input == InputClass.ExplicitCommand)
    }

    /// 进程内单调毫秒（相对本上下文创建时刻；保证同一 MemoryPipeline 内排序稳定）。
    public func nowMs(): Int64 {
        return (MonoTime.now() - start).toMilliseconds()
    }
}

/// TaskPlanner：生成并执行任务图。
public class TaskPlanner {
    public init() {}

    // ------------------------------------------------------------------
    // plan：按输入类型生成 TaskGraph
    // ------------------------------------------------------------------

    public func plan(input: InputClass, text: String, info: RequiredInfo, ctx: ExecutionContext): TaskGraph {
        let _ = info
        let graph = TaskGraph()
        match (input) {
            case InputClass.ExplicitCommand =>
                match (ExplicitCommandParser.parse(text)) {
                    case Some(ExplicitDeviceAction.Light(target)) =>
                        ctx.target = Some(target)
                        graph.add("get_state", TaskStepKind.GetState, [],
                            "读取设备快照（判断 AUTO/REMOTE 前置条件）")
                        graph.add("ensure_remote", TaskStepKind.EnsureRemote, ["get_state"],
                            "若 AUTO 则 set_control_mode(REMOTE)")
                        graph.add("set_light", TaskStepKind.SetLight, ["ensure_remote"],
                            "set_light(" + target.toString() + ")")
                        graph.add("verify_light", TaskStepKind.VerifyLight, ["set_light"],
                            "回读验证 reported.power=" + target.toString())
                    case Some(ExplicitDeviceAction.ControlModeAction(mode)) =>
                        ctx.target_mode = Some(mode)
                        graph.add("get_state", TaskStepKind.GetState, [],
                            "读取设备快照（模式命令前置事实）")
                        graph.add("set_control_mode", TaskStepKind.SetControlMode, ["get_state"],
                            "set_control_mode(" + mode.toString() + ")")
                        graph.add("verify_control_mode", TaskStepKind.VerifyControlMode,
                            ["set_control_mode"], "回读验证 control_mode=" + mode.toString())
                    case None =>
                        throw ContractError(
                            "ExplicitCommand is not an exact registered action; refusing to infer a target")
                }
            case InputClass.FuzzyRequest =>
                graph.add("get_state", TaskStepKind.GetState, [],
                    "读取快照并确认状态新鲜（FRESH/ONLINE）")
                graph.add("decide_brightness", TaskStepKind.DecideBrightness, ["get_state"],
                    "读 is_bright：暗→开灯，亮→澄清，非新鲜→不自治")
                graph.add("ensure_remote", TaskStepKind.EnsureRemote, ["decide_brightness"],
                    "若 AUTO 则 set_control_mode(REMOTE)")
                graph.add("set_light", TaskStepKind.SetLight, ["ensure_remote"],
                    "set_light(目标)")
                graph.add("verify_light", TaskStepKind.VerifyLight, ["set_light"],
                    "回读验证")
            case InputClass.AutonomousEvent =>
                graph.add("check_authorization", TaskStepKind.CheckAuthorization, [],
                    "自治事件授权检查")
                graph.add("get_state", TaskStepKind.GetState, ["check_authorization"],
                    "读取快照并确认状态新鲜")
                graph.add("decide_motion", TaskStepKind.DecideMotion, ["get_state"],
                    "motion+is_bright 决策：必要时执行")
                graph.add("ensure_remote", TaskStepKind.EnsureRemote, ["decide_motion"],
                    "若 AUTO 则 set_control_mode(REMOTE)")
                graph.add("set_light", TaskStepKind.SetLight, ["ensure_remote"],
                    "set_light(目标)")
                graph.add("verify_light", TaskStepKind.VerifyLight, ["set_light"],
                    "回读验证")
        }
        return graph
    }

    // ------------------------------------------------------------------
    // execute：按拓扑序执行，检查点 + 失败边界
    // ------------------------------------------------------------------

    public func execute(graph: TaskGraph, ctx: ExecutionContext): RunOutcome {
        let done = ArrayList<String>()
        while (done.size < graph.size()) {
            if (ctx.isTerminal()) {
                break
            }
            var nextStep: Option<TaskStep> = None
            for (s in graph.steps) {
                if (listContains(done, s.id)) {
                    continue
                }
                if (allDepsDone(s, done)) {
                    nextStep = Some(s)
                    break
                }
            }
            match (nextStep) {
                case None =>
                    ctx.outcome = RunOutcome.Aborted("任务图无法推进（缺失依赖或存在环）")
                    break
                case Some(s) =>
                    runStep(s, ctx)
                    done.add(s.id)
            }
        }
        return ctx.outcome
    }

    // ------------------------------------------------------------------
    // 步骤执行
    // ------------------------------------------------------------------

    private func runStep(s: TaskStep, ctx: ExecutionContext): Unit {
        ctx.log("-- step[" + s.id + "] " + s.description)
        match (s.kind) {
            case TaskStepKind.GetState => execGetState(ctx)
            case TaskStepKind.CheckAuthorization => execCheckAuthorization(ctx)
            case TaskStepKind.DecideBrightness => execDecideBrightness(ctx)
            case TaskStepKind.DecideMotion => execDecideMotion(ctx)
            case TaskStepKind.EnsureRemote => execEnsureRemote(ctx)
            case TaskStepKind.SetLight => execSetLight(ctx)
            case TaskStepKind.VerifyLight => execVerifyLight(ctx)
            case TaskStepKind.SetControlMode => execSetTargetControlMode(ctx)
            case TaskStepKind.VerifyControlMode => execVerifyControlMode(ctx)
        }
    }

    private func execGetState(ctx: ExecutionContext): Unit {
        try {
            let snap = ctx.registry.getStateTool().get(ctx.device_id)
            ctx.snapshot = Some(snap)
            let desc = snap.gateway.availability.toString() +
                " mode=" + snap.device.control_mode.toString() +
                " light=" + snap.device.actuators.light.reported.power.toString() +
                " is_bright=" + snap.device.sensors.is_bright.toString() +
                " motion=" + snap.device.sensors.motion_detected.toString()
            ctx.log("get_state -> " + desc)
            ctx.record("tool:get_state", EvidenceLevel.E1, "snapshot " + desc)
        } catch (e: Exception) {
            ctx.outcome = RunOutcome.Aborted("get_state 失败：" + e.toString())
            ctx.record("tool:get_state", EvidenceLevel.E0, "get_state 抛异常")
        }
    }

    private func execCheckAuthorization(ctx: ExecutionContext): Unit {
        if (!ctx.policy.isAuthorized(ctx.device_id, AutonomyPolicy.ACTION_SET_LIGHT)) {
            ctx.outcome = RunOutcome.NoOp("未授权：设备 '${ctx.device_id}' 不在自治策略名单内，跳过自治动作")
            ctx.record("policy", EvidenceLevel.E0, "授权检查未通过，跳过自治动作")
            return
        }
        ctx.log("授权检查通过（set_light 允许）")
        ctx.record("policy", EvidenceLevel.E0, "授权检查通过")
    }

    /// 模糊需求决策（场景 B）：新鲜→读 is_bright；暗→ON；亮→澄清；STALE/OFFLINE→升级人工。
    private func execDecideBrightness(ctx: ExecutionContext): Unit {
        var snap: DeviceSnapshot
        match (ctx.snapshot) {
            case Some(s) => snap = s
            case None =>
                ctx.outcome = RunOutcome.Aborted("缺少状态快照，无法决策")
                return
        }
        // 绝对规则：STALE/OFFLINE 不得做自治决策
        match (snap.gateway.availability) {
            case Availability.ONLINE => ()
            case Availability.STALE =>
                ctx.outcome = RunOutcome.Escalated("无法确认当前亮度（状态 STALE），不自动控制")
                ctx.record("planner", EvidenceLevel.E1, "STALE 状态拒绝自治决策")
                return
            case Availability.OFFLINE =>
                ctx.outcome = RunOutcome.Escalated("设备 OFFLINE，无法确认亮度，不自动控制")
                ctx.record("planner", EvidenceLevel.E1, "OFFLINE 状态拒绝自治决策")
                return
        }
        if (snap.device.sensors.is_bright) {
            ctx.outcome = RunOutcome.Clarified("当前环境是亮的；是否仍要开灯？")
            ctx.log("决策：is_bright=true → 澄清")
            ctx.record("planner", EvidenceLevel.E0, "is_bright=true，向用户澄清")
            return
        }
        ctx.target = Some(Power.ON)
        ctx.log("决策：is_bright=false → 开灯")
        ctx.record("planner", EvidenceLevel.E0, "is_bright=false，目标 ON")
    }

    /// 事件决策（场景 C）：授权 + 新鲜 + motion/is_bright → 必要时执行。
    private func execDecideMotion(ctx: ExecutionContext): Unit {
        var snap: DeviceSnapshot
        match (ctx.snapshot) {
            case Some(s) => snap = s
            case None =>
                ctx.outcome = RunOutcome.Aborted("缺少状态快照，无法决策")
                return
        }
        if (!ctx.policy.isAuthorized(ctx.device_id, AutonomyPolicy.ACTION_SET_LIGHT)) {
            ctx.outcome = RunOutcome.NoOp("未授权：跳过自治动作")
            return
        }
        match (snap.gateway.availability) {
            case Availability.ONLINE => ()
            case Availability.STALE =>
                ctx.outcome = RunOutcome.NoOp("状态 STALE：不做自治决策")
                ctx.record("planner", EvidenceLevel.E1, "STALE 状态拒绝自治决策")
                return
            case Availability.OFFLINE =>
                ctx.outcome = RunOutcome.NoOp("设备 OFFLINE：不做自治决策")
                ctx.record("planner", EvidenceLevel.E1, "OFFLINE 状态拒绝自治决策")
                return
        }
        let motion = snap.device.sensors.motion_detected
        let bright = snap.device.sensors.is_bright
        let desired = if (motion && !bright) { Power.ON } else { Power.OFF }
        let current = snap.device.actuators.light.reported.power
        if (snap.device.control_mode == ControlMode.AUTO) {
            // AUTO 模式：设备本地规则权威，Agent 不越权 set_light（绝对规则）
            if (current == desired) {
                ctx.outcome = RunOutcome.NoOp("AUTO 本地规则已满足（灯=" + current.toString() + "），无需 Agent 动作")
            } else {
                ctx.outcome = RunOutcome.NoOp(
                    "AUTO 模式下状态不一致（灯=" + current.toString() + " 期望=" + desired.toString() +
                    "）：不得 set_light，记录异常")
                ctx.record("planner", EvidenceLevel.E1, "AUTO 模式不一致异常，不越权")
            }
            return
        }
        // REMOTE 模式：Agent 负责按传感器纠正
        if (current == desired) {
            ctx.outcome = RunOutcome.NoOp("已为目标状态（灯=" + current.toString() + "），无需动作")
            return
        }
        ctx.target = Some(desired)
        ctx.log("决策：motion=" + motion.toString() + " is_bright=" + bright.toString() +
            " 当前灯=" + current.toString() + " → 目标 " + desired.toString())
        ctx.record("planner", EvidenceLevel.E0, "事件决策目标 " + desired.toString())
    }

    /// 模式前置：确保 REMOTE 后 set_light 才合法。
    private func execEnsureRemote(ctx: ExecutionContext): Unit {
        if (ctx.target.isNone()) {
            ctx.log("跳过 ensure_remote：无目标动作")
            return
        }
        var snap: DeviceSnapshot
        match (ctx.snapshot) {
            case Some(s) => snap = s
            case None =>
                ctx.outcome = RunOutcome.Aborted("缺少状态快照，无法判断模式")
                return
        }
        var fresh = false
        match (snap.gateway.availability) {
            case Availability.ONLINE => fresh = true
            case _ => ()
        }
        if (!fresh) {
            if (ctx.input == InputClass.ExplicitCommand) {
                // 明确指令：不依赖陈旧事实做决策。STALE/OFFLINE 快照中的 mode 字段
                // 不可信（绝对规则），因此直接发幂等的 set_control_mode(REMOTE) 盲确保：
                // 已 REMOTE → 幂等成功；AUTO → 切换。只有设备离线（FAILED）才升级人工。
                ctx.log("降级：状态非新鲜（明确指令不依赖陈旧事实），盲确保 REMOTE（幂等）")
                ctx.record("planner", EvidenceLevel.E1, "明确指令 STALE/OFFLINE 降级：盲确保 REMOTE")
                if (execSetControlMode(ctx, ControlMode.REMOTE)) {
                    ctx.remote_confirmed = true
                }
                return
            }
            if (ctx.input == InputClass.AutonomousEvent) {
                ctx.outcome = RunOutcome.NoOp("状态非新鲜（STALE/OFFLINE）：不做自治决策")
            } else {
                ctx.outcome = RunOutcome.Escalated("状态非新鲜（STALE/OFFLINE）：无法确认环境事实，不自动控制")
            }
            ctx.record("planner", EvidenceLevel.E1, "非新鲜状态拒绝自治动作")
            return
        }
        if (snap.device.control_mode == ControlMode.REMOTE) {
            ctx.remote_confirmed = true
            ctx.log("已处于 REMOTE，跳过模式切换")
            return
        }
        ctx.log("control_mode=AUTO → 切换 REMOTE")
        if (execSetControlMode(ctx, ControlMode.REMOTE)) {
            ctx.remote_confirmed = true
        }
    }

    /// 执行 set_control_mode；返回是否确认模式已切换。UNKNOWN → 回读确认；Retry 复用 request_id。
    private func execSetControlMode(ctx: ExecutionContext, mode: ControlMode): Bool {
        let requestId = ctx.ids.next("mode")
        var attempts: Int64 = 0
        while (attempts < FailureRouter.MAX_ATTEMPTS) {
            let result = ctx.registry.setControlModeTool().set(ctx.device_id, mode, requestId)
            match (result) {
                case ToolExecutionResult.Success(_) =>
                    ctx.log("set_control_mode(" + mode.toString() + ") -> SUCCESS")
                    ctx.record("tool:set_control_mode", EvidenceLevel.E1, "模式切换成功 " + mode.toString())
                    return true
                case ToolExecutionResult.Unknown(_) =>
                    // 绝对规则：UNKNOWN 不推断；经 get_state 回读确认
                    ctx.unknown_occurred = true
                    ctx.log("set_control_mode -> UNKNOWN；经 get_state 回读确认")
                    let confirmed = reconfirmMode(ctx, mode)
                    if (confirmed) {
                        ctx.record("tool:set_control_mode", EvidenceLevel.E1,
                            "UNKNOWN 后回读确认 " + mode.toString())
                    } else {
                        ctx.outcome = RunOutcome.Escalated("模式切换结果 UNKNOWN 且回读未确认，需人工确认")
                    }
                    return confirmed
                case ToolExecutionResult.Failed(_) => ()
            }
            let route = ctx.router.route(result, "set_control_mode", attempts, ctx.autonomous())
            match (route.action) {
                case FailureAction.Retry =>
                    attempts += 1 // 复用同一 request_id
                case FailureAction.EscalateToHuman =>
                    ctx.outcome = RunOutcome.Escalated(route.reason)
                    return false
                case FailureAction.Abort =>
                    ctx.outcome = RunOutcome.Aborted(route.reason)
                    return false
                case FailureAction.Degrade =>
                    ctx.outcome = RunOutcome.Escalated("set_control_mode 无可用降级路径：" + route.reason)
                    return false
            }
        }
        ctx.outcome = RunOutcome.Escalated(
            "set_control_mode 重试耗尽（" + FailureRouter.MAX_ATTEMPTS.toString() + " 次）")
        return false
    }

    /// 回读确认模式（UNKNOWN 后的重新确认）。
    private func reconfirmMode(ctx: ExecutionContext, mode: ControlMode): Bool {
        let re: Option<DeviceSnapshot> = try {
            Some(ctx.registry.getStateTool().get(ctx.device_id))
        } catch (e: Exception) {
            None
        }
        var confirmed = false
        match (re) {
            case Some(s) =>
                ctx.snapshot = Some(s)
                confirmed = (s.gateway.availability == Availability.ONLINE &&
                    s.device.control_mode == mode)
            case None => ()
        }
        if (confirmed) {
            ctx.log("回读确认 control_mode=" + mode.toString())
        } else {
            ctx.log("回读未确认 control_mode（期望 " + mode.toString() + "）")
        }
        return confirmed
    }

    /// 明确模式命令步骤。目标已经由共享白名单解析器写入 ctx.target_mode。
    private func execSetTargetControlMode(ctx: ExecutionContext): Unit {
        var mode: ControlMode
        match (ctx.target_mode) {
            case Some(value) => mode = value
            case None =>
                ctx.outcome = RunOutcome.Aborted("缺少精确 control_mode 目标，拒绝执行")
                return
        }
        match (ctx.snapshot) {
            case Some(snapshot) =>
                if (snapshot.gateway.availability == Availability.ONLINE &&
                    snapshot.device.control_mode == mode) {
                    ctx.log("control_mode 已为 " + mode.toString() + "，跳过重复命令并继续回读验证")
                    return
                }
            case None =>
                ctx.outcome = RunOutcome.Aborted("缺少状态快照，拒绝模式命令")
                return
        }
        let _ = execSetControlMode(ctx, mode)
    }

    /// 模式命令必须以新鲜 get_state 回读收口，不能只依据 Tool SUCCESS。
    private func execVerifyControlMode(ctx: ExecutionContext): Unit {
        var mode: ControlMode
        match (ctx.target_mode) {
            case Some(value) => mode = value
            case None =>
                ctx.outcome = RunOutcome.Aborted("缺少精确 control_mode 目标，无法验证")
                return
        }
        let re: Option<DeviceSnapshot> = try {
            Some(ctx.registry.getStateTool().get(ctx.device_id))
        } catch (e: Exception) {
            None
        }
        match (re) {
            case None =>
                ctx.outcome = RunOutcome.Escalated("模式命令回读失败，无法确认 control_mode")
            case Some(snapshot) =>
                ctx.snapshot = Some(snapshot)
                if (snapshot.gateway.availability == Availability.ONLINE &&
                    snapshot.device.control_mode == mode) {
                    ctx.log("验证：control_mode=" + mode.toString() + "（E1 软件层回读，非实体证据）")
                    ctx.record("tool:get_state", EvidenceLevel.E1,
                        "验证成功 control_mode=" + mode.toString())
                    if (ctx.unknown_occurred) {
                        ctx.outcome = RunOutcome.CompletedWithWarning(
                            "模式命令结果 UNKNOWN，经 get_state 回读确认已达目标（软件层）")
                    } else {
                        ctx.outcome = RunOutcome.Completed
                    }
                } else {
                    ctx.outcome = RunOutcome.Escalated(
                        "模式命令回读未达目标（期望 " + mode.toString() +
                        "，实际 " + snapshot.device.control_mode.toString() + "）")
                }
        }
    }

    /// 执行 set_light。规则：必须已确认 REMOTE；UNKNOWN 不推断，由 verify 回读；Retry 复用 request_id。
    private func execSetLight(ctx: ExecutionContext): Unit {
        var power: Power
        match (ctx.target) {
            case Some(p) => power = p
            case None =>
                ctx.log("跳过 set_light：无目标")
                return
        }
        // 绝对规则：AUTO 模式下不得 set_light（双重校验：前置 ensure_remote 已确认 REMOTE）
        if (!ctx.remote_confirmed) {
            ctx.outcome = RunOutcome.Aborted("未确认 REMOTE 模式，拒绝 set_light（AUTO 模式规则）")
            ctx.record("planner", EvidenceLevel.E1, "规则拦截：AUTO 下不 set_light")
            return
        }
        var attempts: Int64 = 0
        var degrades: Int64 = 0
        while (attempts < FailureRouter.MAX_ATTEMPTS && degrades < 2) {
            // 首次生成 request_id；Retry 必须复用（绝对规则）
            if (ctx.request_id == "") {
                ctx.request_id = ctx.ids.next("light")
            }
            let result = ctx.registry.setLightTool().set(ctx.device_id, power, ctx.request_id)
            match (result) {
                case ToolExecutionResult.Success(_) =>
                    ctx.log("set_light(" + power.toString() + ") -> SUCCESS（软件层，仍需回读验证）")
                    ctx.record("tool:set_light", EvidenceLevel.E1, "set_light SUCCESS（软件层）")
                    return
                case ToolExecutionResult.Unknown(_) =>
                    // 绝对规则：超时 UNKNOWN 不得推断成败；由 verify 步骤回读确认
                    ctx.unknown_occurred = true
                    ctx.log("set_light -> UNKNOWN：不得推断成功/失败；verify 步骤回读确认")
                    ctx.record("tool:set_light", EvidenceLevel.E1, "set_light UNKNOWN（RESULT_TIMEOUT）")
                    return
                case ToolExecutionResult.Failed(_) => ()
            }
            let route = ctx.router.route(result, "set_light", attempts, ctx.autonomous())
            match (route.action) {
                case FailureAction.Retry =>
                    attempts += 1 // 复用同一 request_id
                case FailureAction.Degrade =>
                    // MODE_CONFLICT：AUTO 下被拒 → 先切 REMOTE（新幂等键），再以新 id 重发。
                    // 设备已确定性拒绝（命令未执行），重发属新命令 → 新 request_id；
                    // 复用原 id 只会被设备幂等台账 Replay 原拒绝结果（契约 14.1）。
                    ctx.log("降级：MODE_CONFLICT → 先切 REMOTE 再重发")
                    let ok = execSetControlMode(ctx, ControlMode.REMOTE)
                    if (!ok) {
                        return
                    }
                    ctx.remote_confirmed = true
                    ctx.request_id = ctx.ids.next("light")
                    attempts = 0
                    degrades += 1
                case FailureAction.EscalateToHuman =>
                    ctx.outcome = RunOutcome.Escalated(route.reason)
                    ctx.record("failure", EvidenceLevel.E1, route.reason)
                    return
                case FailureAction.Abort =>
                    ctx.outcome = RunOutcome.Aborted(route.reason)
                    ctx.record("failure", EvidenceLevel.E1, route.reason)
                    return
            }
        }
        if (degrades >= 2) {
            ctx.outcome = RunOutcome.Escalated("set_light 降级重试耗尽（MODE_CONFLICT 反复出现），需人工确认")
        } else {
            ctx.outcome = RunOutcome.Escalated("set_light 重试耗尽（" + FailureRouter.MAX_ATTEMPTS.toString() + " 次）")
        }
    }

    /// 回读验证（场景 A/B/C 的 verify 步骤）：软件层证据 E1，非实体证据。
    private func execVerifyLight(ctx: ExecutionContext): Unit {
        var power: Power
        match (ctx.target) {
            case Some(p) => power = p
            case None =>
                ctx.log("跳过 verify：无目标")
                return
        }
        let re: Option<DeviceSnapshot> = try {
            Some(ctx.registry.getStateTool().get(ctx.device_id))
        } catch (e: Exception) {
            None
        }
        match (re) {
            case None =>
                ctx.outcome = RunOutcome.Escalated("回读失败，无法验证灯状态，需人工确认")
            case Some(s) =>
                // 保存本次最终回读，供 Product Agent TaskRecord 返回已验证快照。
                ctx.snapshot = Some(s)
                let actual = s.device.actuators.light.reported.power
                if (actual == power) {
                    ctx.log("验证：reported.power=" + power.toString() + "（E1 软件层回读，非实体证据）")
                    ctx.record("tool:get_state", EvidenceLevel.E1, "验证成功 reported.power=" + power.toString())
                    if (ctx.unknown_occurred) {
                        ctx.outcome = RunOutcome.CompletedWithWarning(
                            "命令结果 UNKNOWN，经 get_state 回读确认已达目标（软件层）")
                    } else {
                        ctx.outcome = RunOutcome.Completed
                    }
                } else {
                    ctx.log("验证失败：期望 " + power.toString() + "，实际 " + actual.toString())
                    ctx.record("tool:get_state", EvidenceLevel.E1,
                        "验证失败 期望=" + power.toString() + " 实际=" + actual.toString())
                    if (ctx.unknown_occurred) {
                        ctx.outcome = RunOutcome.Escalated("命令结果 UNKNOWN 且回读未达目标，需人工确认")
                    } else {
                        ctx.outcome = RunOutcome.Escalated(
                            "执行后回读未达目标（实际 " + actual.toString() + "），需人工确认")
                    }
                }
        }
    }

    // ------------------------------------------------------------------
    // 图工具
    // ------------------------------------------------------------------

    private static func allDepsDone(s: TaskStep, done: ArrayList<String>): Bool {
        for (d in s.depends_on) {
            if (!listContains(done, d)) {
                return false
            }
        }
        return true
    }

    private static func listContains(list: ArrayList<String>, id: String): Bool {
        for (x in list) {
            if (x == id) {
                return true
            }
        }
        return false
    }

}
