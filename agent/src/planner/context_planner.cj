// context_planner.cj —— ContextPlanner / BootstrapContext / AutonomyPolicy（agent.planner 包）
//
// 职责：
//   1. BootstrapContext：从 project.json（JSON 解析）与 CURRENT_STATE.md（行级提取）
//      加载最小事实（目标、状态、设备、自治策略依据），不加载凭据或本机路径；
//   2. ContextPlanner.classifyInput：识别 ExplicitCommand / FuzzyRequest / AutonomousEvent；
//   3. ContextPlanner.determineRequiredInfo：决定需要检索哪些设备信息；
//   4. AutonomyPolicy：自治事件动作授权（场景 C 的「检查授权」）。

package agent.planner

import agent.internal.*
import std.collection.*
import std.fs.*

// ---------------------------------------------------------------------------
// 输入分类
// ---------------------------------------------------------------------------

/// 三种输入类型（ARCHITECTURE.md「统一运行时」）。
public enum InputClass <: ToString {
    | ExplicitCommand
    | FuzzyRequest
    | AutonomousEvent

    public func toString(): String {
        match (this) {
            case InputClass.ExplicitCommand => "ExplicitCommand"
            case InputClass.FuzzyRequest => "FuzzyRequest"
            case InputClass.AutonomousEvent => "AutonomousEvent"
        }
    }

    public operator func ==(right: InputClass): Bool {
        return this.toString() == right.toString()
    }
}

/// 需要检索的设备信息（determineRequiredInfo 输出）。
public struct RequiredInfo {
    public let need_state: Bool
    public let need_fresh_state: Bool
    public let need_is_bright: Bool
    public let need_motion: Bool
    public let need_control_mode: Bool
    public let need_light_reported: Bool
    public let need_authorization: Bool

    public init(
        need_state: Bool,
        need_fresh_state: Bool,
        need_is_bright: Bool,
        need_motion: Bool,
        need_control_mode: Bool,
        need_light_reported: Bool,
        need_authorization: Bool
    ) {
        this.need_state = need_state
        this.need_fresh_state = need_fresh_state
        this.need_is_bright = need_is_bright
        this.need_motion = need_motion
        this.need_control_mode = need_control_mode
        this.need_light_reported = need_light_reported
        this.need_authorization = need_authorization
    }

    public func describe(): String {
        return "state=${need_state} fresh=${need_fresh_state} is_bright=${need_is_bright} " +
            "motion=${need_motion} control_mode=${need_control_mode} " +
            "light_reported=${need_light_reported} authorization=${need_authorization}"
    }
}

/// ContextPlanner：输入分类 + 所需信息规划。
public class ContextPlanner {
    /// 明确指令特征词（动作意图明确）。
    public static let CMD_VERBS: Array<String> = [
        "开灯", "打开灯", "把灯打开", "开启灯", "点亮",
        "关灯", "关掉灯", "把灯关掉", "关闭灯", "关掉", "关闭",
        "设置", "切换", "打开", "开一下", "关一下"
    ]

    /// 模糊需求特征词（环境感受，无明确动作对象/参数）。
    public static let FUZZY_KEYWORDS: Array<String> = [
        "暗", "亮", "黑", "看不清", "太暗", "太亮", "有点", "感觉", "屋里", "房间"
    ]

    /// 自治事件名（契约第 7 节）。
    public static let EVENT_NAMES: Array<String> = [
        "motion_changed", "brightness_changed", "light_reported_changed", "control_mode_changed"
    ]

    public init() {}

    /// 识别输入类型。否定、疑问或未注册的动作措辞直接拒绝，防止后续 Planner
    /// 把它们反向或默认解释成实体动作；真正的模糊环境诉求仍归为 FuzzyRequest。
    public func classifyInput(text: String): InputClass {
        let t = text.trimStart().trimEnd()
        if (t.startsWith("event:") || t.startsWith("事件:")) {
            return InputClass.AutonomousEvent
        }
        if (containsAny(t, ContextPlanner.EVENT_NAMES)) {
            return InputClass.AutonomousEvent
        }
        if (ExplicitCommandParser.hasNegation(t) || ExplicitCommandParser.isQuestion(t)) {
            throw ContractError("negated or interrogative input requires clarification")
        }
        match (ExplicitCommandParser.parse(t)) {
            case Some(_) => return InputClass.ExplicitCommand
            case None => ()
        }
        if (containsAny(t, ContextPlanner.CMD_VERBS)) {
            throw ContractError("action-like input is not an exact registered command")
        }
        return InputClass.FuzzyRequest
    }

    /// 根据输入类型决定需要检索的设备信息。
    /// @param text 原始输入文本（保留：供意图细化使用）
    public func determineRequiredInfo(input: InputClass, text: String): RequiredInfo {
        let _ = text
        match (input) {
            case InputClass.ExplicitCommand =>
                // 需要状态以判断模式前置条件 + 执行后回读验证
                return RequiredInfo(true, true, false, false, true, true, false)
            case InputClass.FuzzyRequest =>
                // 必须确认状态新鲜，读取 is_bright 做决策
                return RequiredInfo(true, true, true, false, false, true, false)
            case InputClass.AutonomousEvent =>
                // 需要授权检查 + 新鲜状态 + motion/is_bright 决策
                return RequiredInfo(true, true, true, true, false, true, true)
        }
    }

    private static func containsAny(text: String, keywords: Array<String>): Bool {
        for (k in keywords) {
            if (text.contains(k)) {
                return true
            }
        }
        return false
    }
}

// ---------------------------------------------------------------------------
// 自治授权策略（场景 C 的「检查授权」）
// ---------------------------------------------------------------------------

/// 自治事件授权策略：哪些设备允许 Agent 在事件驱动下自主控制灯。
/// 默认不授权任何设备；由 Bootstrap 或显式配置 allow()。
public class AutonomyPolicy {
    public static let ACTION_SET_LIGHT: String = "set_light"
    public static let ACTION_SET_CONTROL_MODE: String = "set_control_mode"

    private var allowedDevices: ArrayList<String> = ArrayList<String>()

    public init() {}

    public func allow(deviceId: String): Unit {
        if (!isAllowedDevice(deviceId)) {
            allowedDevices.add(deviceId)
        }
    }

    public func isAuthorized(deviceId: String, action: String): Bool {
        // 自治动作只涉及灯控制：设备在名单内即授权 set_light 及其前置 set_control_mode
        if (action != AutonomyPolicy.ACTION_SET_LIGHT && action != AutonomyPolicy.ACTION_SET_CONTROL_MODE) {
            return false
        }
        return isAllowedDevice(deviceId)
    }

    public func isAllowedDevice(deviceId: String): Bool {
        for (d in allowedDevices) {
            if (d == deviceId) {
                return true
            }
        }
        return false
    }
}

// ---------------------------------------------------------------------------
// BootstrapContext：从 project.json 与 CURRENT_STATE.md 加载最小事实
// ---------------------------------------------------------------------------

/// 最小事实（Bootstrap 产物）。
public struct BootstrapFacts {
    public let goal: String
    public let repo_status: String
    public let agent_status: String
    public let agent_note: String
    public let auth_home_status: String
    public let default_device_id: String
    public let state_summary: String

    public init(
        goal: String,
        repo_status: String,
        agent_status: String,
        agent_note: String,
        auth_home_status: String,
        default_device_id: String,
        state_summary: String
    ) {
        this.goal = goal
        this.repo_status = repo_status
        this.agent_status = agent_status
        this.agent_note = agent_note
        this.auth_home_status = auth_home_status
        this.default_device_id = default_device_id
        this.state_summary = state_summary
    }

    public func describe(): String {
        return "goal=${goal} | repo=${repo_status} agent=${agent_status} auth=${auth_home_status} " +
            "device=${default_device_id} | ${state_summary}"
    }
}

/// BootstrapContext：加载最小事实（AGENTS.md：不把未实测事实当证据，缺失置 UNKNOWN）。
public class BootstrapContext {
    public let facts: BootstrapFacts

    /// 从原始文本解析（确定性，供自检）。
    public init(projectJson: String, currentStateMd: String) {
        facts = BootstrapContext.parse(projectJson, currentStateMd)
    }

    /// 从文件加载；任一文件读取失败时返回 None（调用方决定回退）。
    public static func fromFiles(projectJsonPath: String, currentStateMdPath: String): Option<BootstrapContext> {
        let pj = readTextFile(projectJsonPath)
        let cm = readTextFile(currentStateMdPath)
        match (pj) {
            case Some(pjText) =>
                match (cm) {
                    case Some(cmText) => return Some(BootstrapContext(pjText, cmText))
                    case None => return None
                }
            case None => return None
        }
    }

    // ------------------------------------------------------------------
    // 解析实现
    // ------------------------------------------------------------------

    private static func parse(projectJson: String, currentStateMd: String): BootstrapFacts {
        var goal = "UNKNOWN"
        var repoStatus = "UNKNOWN"
        var agentStatus = "UNKNOWN"
        var agentNote = ""
        var authHome = "UNKNOWN"
        var deviceId = "room_node_01" // physical_devices 为空时的默认（mock）

        try {
            let v = JsonUtil.parse(projectJson)
            let fields = JsonUtil.expectObject(v, "project.json")
            goal = stringField(fields, "goal")
            repoStatus = stringField(fields, "status")
            match (JsonUtil.optional(fields, "modules")) {
                case Some(mv) =>
                    let mfields = JsonUtil.expectObject(mv, "modules")
                    match (JsonUtil.optional(mfields, "agent")) {
                        case Some(av) =>
                            let af = JsonUtil.expectObject(av, "modules.agent")
                            agentStatus = stringField(af, "status")
                            agentNote = stringField(af, "note")
                        case None => ()
                    }
                case None => ()
            }
            match (JsonUtil.optional(fields, "capabilities")) {
                case Some(cv) =>
                    let cf = JsonUtil.expectObject(cv, "capabilities")
                    match (JsonUtil.optional(cf, "authorized_home_autonomy")) {
                        case Some(av) =>
                            let af = JsonUtil.expectObject(av, "capabilities.authorized_home_autonomy")
                            authHome = stringField(af, "status")
                        case None => ()
                    }
                case None => ()
            }
            match (JsonUtil.optional(fields, "physical_devices")) {
                case Some(dv) =>
                    match (dv) {
                        case JArray(items) =>
                            if (items.size > 0) {
                                deviceId = firstDeviceId(items)
                            }
                        case _ => ()
                    }
                case None => ()
            }
        } catch (e: Exception) {
            goal = "UNKNOWN"
            repoStatus = "UNKNOWN"
            agentStatus = "UNKNOWN"
            agentNote = "project.json 解析失败: " + e.toString()
        }

        let summary = extractStateSummary(currentStateMd)
        return BootstrapFacts(goal, repoStatus, agentStatus, agentNote, authHome, deviceId, summary)
    }

    private static func stringField(fields: Array<(String, JsonValue)>, key: String): String {
        match (JsonUtil.optional(fields, key)) {
            case Some(v) =>
                match (v) {
                    case JString(s) => return s
                    case _ => return ""
                }
            case None => return ""
        }
    }

    /// physical_devices 非空时的首个逻辑设备 id：优先 logical_device_id，
    /// 兼容旧文件的 device_id，最后才回退资产字段 id。
    private static func firstDeviceId(items: Array<JsonValue>): String {
        match (items[0]) {
            case JObject(fields) =>
                let viaLogicalId = stringField(fields, "logical_device_id")
                if (viaLogicalId.size > 0) {
                    return viaLogicalId
                }
                let viaDeviceId = stringField(fields, "device_id")
                if (viaDeviceId.size > 0) {
                    return viaDeviceId
                }
                let viaId = stringField(fields, "id")
                if (viaId.size > 0) {
                    return viaId
                }
                return "UNKNOWN_DEVICE"
            case _ => return "UNKNOWN_DEVICE"
        }
    }

    /// 从 CURRENT_STATE.md 提取最小摘要：更新日期 + 已完成条目数 + 部分完成条目数。
    private static func extractStateSummary(md: String): String {
        var date = "UNKNOWN"
        var doneCount: Int64 = 0
        var partialCount: Int64 = 0
        var section = "none"
        let lines = md.split("\n")
        for (line in lines) {
            let t = line.trimStart()
            if (t.startsWith("## ")) {
                if (t.contains("已完成")) {
                    section = "done"
                } else if (t.contains("部分完成")) {
                    section = "partial"
                } else {
                    section = "none"
                }
                continue
            }
            if (t.contains("更新日期")) {
                let parts = t.split("：")
                if (parts.size >= 2) {
                    date = parts[1].split("。")[0].trimStart().trimEnd()
                }
                continue
            }
            if (section == "done" && t.startsWith("- ")) {
                doneCount += 1
            }
            if (section == "partial" && t.startsWith("- ")) {
                partialCount += 1
            }
        }
        return "更新:${date} 已完成:${doneCount} 条 部分完成:${partialCount} 条"
    }

    /// 读取文本文件（UTF-8）。失败返回 None。
    private static func readTextFile(path: String): Option<String> {
        try {
            let f = File(path, Read)
            let buf = Array<Byte>(4096, { _ => 0 })
            let parts = ArrayList<Byte>()
            while (true) {
                let n = f.read(buf)
                if (n <= 0) {
                    break
                }
                for (i in 0..n) {
                    parts.add(buf[i])
                }
                if (n < 4096) {
                    break
                }
            }
            f.close()
            if (parts.size == 0) {
                return Some("")
            }
            return Some(String.fromUtf8(parts.toArray()))
        } catch (e: Exception) {
            return None
        }
    }
}
