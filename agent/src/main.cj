// main.cj —— Agent 运行时入口与自检（agent 包）
//
// 组成：
//   1) SelfCheck.run()      —— 原有 72 项断言：agent.contract 数据模型严格性 +
//                              MockDeviceAdapter 全部模拟行为（保持可复现）；
//   2) RuntimeCheck.run()   —— 新组件断言：ContextPlanner 分类 / RequiredInfo /
//                              TaskGraph 结构 / ToolRegistry 声明 / FailureRouter
//                              四类处置 / MemoryPipeline / BootstrapContext；
//   3) Scenarios.runAll()   —— 三种场景端到端演示（契约第 18 节）：
//                              A 明确指令「开灯」：get_state → ensure_remote → set_light → verify
//                              B 模糊需求「屋里暗」：get_state(FRESH) → is_bright 决策 → 执行/澄清
//                              C 事件驱动 motion_changed：授权 → get_state → 决策 → 必要时执行
//
// 绝对规则在执行期强制（见 planner/task_planner.cj）：
//   - STALE/OFFLINE 状态不得做自治决策；
//   - 命令超时 5s → UNKNOWN，不得推断成功/失败，经 get_state 回读确认；
//   - Retry 必须复用原 request_id；
//   - AUTO 模式下不得 set_light。
//
// 运行：任何断言失败时退出码非 0。构建方式见 build.ps1（本机非 ASCII 路径
// 下 cjpm 不可用，使用等价 cjc 多步构建）。

package agent

import agent.contract.*
import agent.internal.*
import agent.adapter.*
import agent.tool.*
import agent.planner.*
import agent.failure.*
import agent.memory.*
import agent.runtime.*
import agent.service.*
import agent.api.*
import std.collection.*
import std.env.*
import std.sync.*
import std.time.*
import std.convert.*

/// 断言辅助（保留原有自检输出格式）。
public class Demo {
    public static let STATE_SAMPLE: String =
        "{\"schema_version\":\"0.1-rc1\",\"type\":\"state\",\"device_id\":\"room_node_01\"," +
        "\"boot_id\":\"boot-a1b2c3\",\"seq\":128,\"uptime_ms\":382901," +
        "\"sensors\":{\"motion_detected\":true,\"is_bright\":false}," +
        "\"actuators\":{\"light\":{\"reported\":{\"power\":\"ON\"}}}," +
        "\"control_mode\":\"AUTO\"}"

    public static let MOTION_EVENT_SAMPLE: String =
        "{\"schema_version\":\"0.1-rc1\",\"type\":\"event\",\"device_id\":\"room_node_01\"," +
        "\"boot_id\":\"boot-a1b2c3\",\"seq\":129,\"uptime_ms\":383210," +
        "\"name\":\"motion_changed\",\"data\":{\"from\":false,\"to\":true}}"

    public static let LIGHT_REPORTED_EVENT_SAMPLE: String =
        "{\"schema_version\":\"0.1-rc1\",\"type\":\"event\",\"device_id\":\"room_node_01\"," +
        "\"boot_id\":\"boot-a1b2c3\",\"seq\":131,\"uptime_ms\":384250," +
        "\"name\":\"light_reported_changed\",\"caused_by\":{\"request_id\":\"cmd-20260821-001\"}," +
        "\"data\":{\"from\":\"OFF\",\"to\":\"ON\"}}"

    public static let SET_LIGHT_SAMPLE: String =
        "{\"schema_version\":\"0.1-rc1\",\"type\":\"command\",\"request_id\":\"cmd-20260821-001\"," +
        "\"device_id\":\"room_node_01\",\"command\":\"set_light\",\"args\":{\"power\":\"ON\"}}"

    public static let RESULT_SUCCESS_SAMPLE: String =
        "{\"schema_version\":\"0.1-rc1\",\"type\":\"command_result\",\"device_id\":\"room_node_01\"," +
        "\"boot_id\":\"boot-a1b2c3\",\"seq\":133,\"uptime_ms\":384600," +
        "\"request_id\":\"cmd-20260821-001\",\"command\":\"set_light\",\"status\":\"SUCCESS\"," +
        "\"reported\":{\"light\":{\"power\":\"ON\"}}}"

    public static let RESULT_FAILED_SAMPLE: String =
        "{\"schema_version\":\"0.1-rc1\",\"type\":\"command_result\",\"device_id\":\"room_node_01\"," +
        "\"boot_id\":\"boot-a1b2c3\",\"seq\":134,\"uptime_ms\":384700," +
        "\"request_id\":\"cmd-20260821-003\",\"command\":\"set_light\",\"status\":\"FAILED\"," +
        "\"error\":{\"code\":\"MODE_CONFLICT\",\"message\":\"set_light is not allowed while control_mode=AUTO\"}}"

    public static let SNAPSHOT_SAMPLE: String =
        "{\"device\":{\"schema_version\":\"0.1-rc1\",\"type\":\"state\",\"device_id\":\"room_node_01\"," +
        "\"boot_id\":\"boot-a1b2c3\",\"seq\":128,\"uptime_ms\":382901," +
        "\"sensors\":{\"motion_detected\":true,\"is_bright\":false}," +
        "\"actuators\":{\"light\":{\"reported\":{\"power\":\"ON\"}}}," +
        "\"control_mode\":\"AUTO\"}," +
        "\"gateway\":{\"availability\":\"ONLINE\",\"last_state_age_ms\":1200}}"

    public static let TOOL_SUCCESS_SAMPLE: String =
        "{\"request_id\":\"cmd-20260821-001\",\"status\":\"SUCCESS\"," +
        "\"result\":{\"reported\":{\"light\":{\"power\":\"ON\"}}}}"

    public static let TOOL_UNKNOWN_SAMPLE: String =
        "{\"request_id\":\"cmd-20260821-001\",\"status\":\"UNKNOWN\"," +
        "\"error\":{\"code\":\"RESULT_TIMEOUT\",\"message\":\"No command_result received within 5 seconds\"}}"

    /// 断言失败返回 1（累计为退出码），并输出 PASS/FAIL。
    public static func check(ok: Bool, name: String): Int64 {
        if (ok) {
            println("[PASS] ${name}")
            return 0
        }
        println("[FAIL] ${name}")
        return 1
    }
}

/// 事件记录器：线程安全地记录订阅收到的消息（供 Mock 适配器自检使用）。
public class EventRecorder {
    private let mutex: Mutex = Mutex()
    private var names: ArrayList<String> = ArrayList<String>()

    public init() {}

    public func record(event: DeviceEvent) {
        mutex.lock()
        try {
            names.add(event.name())
        } finally {
            mutex.unlock()
        }
    }

    public func hasName(name: String): Bool {
        mutex.lock()
        try {
            for (n in names) {
                if (n == name) {
                    return true
                }
            }
            return false
        } finally {
            mutex.unlock()
        }
    }
}

/// 原有自检：契约数据模型 + MockDeviceAdapter（保持 72 项断言）。
public class SelfCheck {
    public static func run(): Int64 {
        var failures: Int64 = 0

        // ---- 1. DeviceState 往返 ----
        let state = DeviceState.fromJson(Demo.STATE_SAMPLE)
        failures += Demo.check(state.toJson() == Demo.STATE_SAMPLE, "DeviceState round-trip")
        failures += Demo.check(state.control_mode == ControlMode.AUTO, "DeviceState control_mode=AUTO")
        failures += Demo.check(state.sensors.motion_detected && !state.sensors.is_bright, "DeviceState sensors")
        failures += Demo.check(state.actuators.light.reported.power == Power.ON, "DeviceState reported.power=ON")

        // ---- 2. DeviceEvent 联合（motion_changed）----
        let ev = DeviceEvent.fromJson(Demo.MOTION_EVENT_SAMPLE)
        failures += Demo.check(ev.name() == "motion_changed", "DeviceEvent name=motion_changed")
        failures += Demo.check(ev.toJson() == Demo.MOTION_EVENT_SAMPLE, "DeviceEvent round-trip")

        // ---- 3. light_reported_changed（带 caused_by.request_id）----
        let ev2 = DeviceEvent.fromJson(Demo.LIGHT_REPORTED_EVENT_SAMPLE)
        failures += Demo.check(ev2.name() == "light_reported_changed", "light_reported_changed name")
        failures += Demo.check(ev2.toJson() == Demo.LIGHT_REPORTED_EVENT_SAMPLE, "light_reported_changed round-trip")

        // ---- 4. Command 联合（set_light）----
        let cmd = Command.fromJson(Demo.SET_LIGHT_SAMPLE)
        failures += Demo.check(cmd.name() == "set_light", "Command name=set_light")
        failures += Demo.check(cmd.toJson() == Demo.SET_LIGHT_SAMPLE, "Command round-trip")

        // ---- 5. CommandResult 联合（SUCCESS / FAILED）----
        let okRes = CommandResult.fromJson(Demo.RESULT_SUCCESS_SAMPLE)
        failures += Demo.check(okRes.toJson() == Demo.RESULT_SUCCESS_SAMPLE, "CommandResult SUCCESS round-trip")
        let failRes = CommandResult.fromJson(Demo.RESULT_FAILED_SAMPLE)
        failures += Demo.check(failRes.toJson() == Demo.RESULT_FAILED_SAMPLE, "CommandResult FAILED round-trip")

        // ---- 6. DeviceSnapshot（get_state 返回）----
        let snap = DeviceSnapshot.fromJson(Demo.SNAPSHOT_SAMPLE)
        failures += Demo.check(snap.toJson() == Demo.SNAPSHOT_SAMPLE, "DeviceSnapshot round-trip")
        failures += Demo.check(snap.gateway.availability == Availability.ONLINE, "Gateway availability=ONLINE")

        // ---- 7. ToolExecutionResult 联合（SUCCESS / UNKNOWN）----
        let toolOk = ToolExecutionResult.fromJson(Demo.TOOL_SUCCESS_SAMPLE)
        failures += Demo.check(toolOk.toJson() == Demo.TOOL_SUCCESS_SAMPLE, "ToolExecutionResult SUCCESS round-trip")
        let toolUnknown = ToolExecutionResult.fromJson(Demo.TOOL_UNKNOWN_SAMPLE)
        failures += Demo.check(toolUnknown.toJson() == Demo.TOOL_UNKNOWN_SAMPLE, "ToolExecutionResult UNKNOWN round-trip")

        // ---- 8. 严格性：非法枚举值必须被拒绝 ----
        try {
            let badPower = "{\"schema_version\":\"0.1-rc1\",\"type\":\"command\"," +
                "\"request_id\":\"r1\",\"device_id\":\"d1\",\"command\":\"set_light\"," +
                "\"args\":{\"power\":\"MID\"}}"
            let _ = Command.fromJson(badPower)
            failures += Demo.check(false, "strict: invalid Power rejected")
        } catch (e: ContractError) {
            failures += Demo.check(true, "strict: invalid Power rejected")
        }

        // ---- 9. 严格性：未知字段（additionalProperties=false）----
        try {
            let badState = "{\"schema_version\":\"0.1-rc1\",\"type\":\"state\",\"device_id\":\"room_node_01\"," +
                "\"boot_id\":\"boot-a1b2c3\",\"seq\":128,\"uptime_ms\":382901," +
                "\"sensors\":{\"motion_detected\":true,\"is_bright\":false}," +
                "\"actuators\":{\"light\":{\"reported\":{\"power\":\"ON\"}}}," +
                "\"control_mode\":\"AUTO\",\"online\":true}"
            let _ = DeviceState.fromJson(badState)
            failures += Demo.check(false, "strict: unknown field rejected")
        } catch (e: ContractError) {
            failures += Demo.check(true, "strict: unknown field rejected")
        }

        // ---- 10. 严格性：schema_version 必须是 0.1-rc1 ----
        try {
            let badVersion = "{\"schema_version\":\"0.2\",\"type\":\"state\",\"device_id\":\"room_node_01\"," +
                "\"boot_id\":\"boot-a1b2c3\",\"seq\":128,\"uptime_ms\":382901," +
                "\"sensors\":{\"motion_detected\":true,\"is_bright\":false}," +
                "\"actuators\":{\"light\":{\"reported\":{\"power\":\"ON\"}}}," +
                "\"control_mode\":\"AUTO\"}"
            let _ = DeviceState.fromJson(badVersion)
            failures += Demo.check(false, "strict: schema_version enforced")
        } catch (e: ContractError) {
            failures += Demo.check(true, "strict: schema_version enforced")
        }

        // ---- 11. 枚举 fromString 严格性 ----
        failures += Demo.check(Power.fromString("ON").isSome() && Power.fromString("MID").isNone(),
            "strict: Power.fromString")
        failures += Demo.check(ControlMode.fromString("REMOTE").isSome() && ControlMode.fromString("MANUAL").isNone(),
            "strict: ControlMode.fromString")

        // ---- 12. control_mode_changed（caused_by = LOCAL_AUTO）----
        let MODE_EVENT_SAMPLE: String =
            "{\"schema_version\":\"0.1-rc1\",\"type\":\"event\",\"device_id\":\"room_node_01\"," +
            "\"boot_id\":\"boot-a1b2c3\",\"seq\":132,\"uptime_ms\":384300," +
            "\"name\":\"control_mode_changed\",\"caused_by\":{\"source\":\"LOCAL_AUTO\"}," +
            "\"data\":{\"from\":\"AUTO\",\"to\":\"REMOTE\"}}"
        let modeEv = DeviceEvent.fromJson(MODE_EVENT_SAMPLE)
        failures += Demo.check(modeEv.name() == "control_mode_changed", "control_mode_changed name")
        failures += Demo.check(modeEv.toJson() == MODE_EVENT_SAMPLE, "control_mode_changed round-trip")

        // ---- 13. set_control_mode 命令 ----
        let MODE_CMD_SAMPLE: String =
            "{\"schema_version\":\"0.1-rc1\",\"type\":\"command\",\"request_id\":\"cmd-20260821-002\"," +
            "\"device_id\":\"room_node_01\",\"command\":\"set_control_mode\",\"args\":{\"mode\":\"REMOTE\"}}"
        let modeCmd = Command.fromJson(MODE_CMD_SAMPLE)
        failures += Demo.check(modeCmd.name() == "set_control_mode", "Command name=set_control_mode")
        failures += Demo.check(modeCmd.toJson() == MODE_CMD_SAMPLE, "set_control_mode round-trip")

        // ---- 14. ToolExecutionResult FAILED：设备错误 / Tool 层错误 ----
        let TOOL_FAILED_DEVICE_SAMPLE: String =
            "{\"request_id\":\"cmd-20260821-001\",\"status\":\"FAILED\"," +
            "\"error\":{\"code\":\"MODE_CONFLICT\",\"message\":\"set_light is not allowed while control_mode=AUTO\"}}"
        let toolFailed = ToolExecutionResult.fromJson(TOOL_FAILED_DEVICE_SAMPLE)
        failures += Demo.check(toolFailed.toJson() == TOOL_FAILED_DEVICE_SAMPLE, "Tool FAILED (DeviceError) round-trip")
        let TOOL_FAILED_TOOL_SAMPLE: String =
            "{\"request_id\":\"cmd-x\",\"status\":\"FAILED\"," +
            "\"error\":{\"code\":\"STALE_STATE\",\"message\":\"device state is stale\"}}"
        let toolFailed2 = ToolExecutionResult.fromJson(TOOL_FAILED_TOOL_SAMPLE)
        failures += Demo.check(toolFailed2.toJson() == TOOL_FAILED_TOOL_SAMPLE, "Tool FAILED (ToolError) round-trip")

        // ---- 15. 字符串转义往返（引号 / 反斜杠 / 非 ASCII）----
        let escCmd = SetLightCommand("r\"1\\x", "灯a", Power.ON)
        let escJson = escCmd.toJson()
        let escBack = Command.fromJson(escJson)
        failures += Demo.check(escBack.toJson() == escJson, "string escaping round-trip")
        failures += Demo.check(escJson.contains("\\\""), "string escaping: quote escaped")

        // ---- 16. \uXXXX 转义解析 ----
        let UNICODE_CMD_SAMPLE: String =
            "{\"schema_version\":\"0.1-rc1\",\"type\":\"command\",\"request_id\":\"cmd-u\"," +
            "\"device_id\":\"\\u4e2d\\u6587\",\"command\":\"set_light\",\"args\":{\"power\":\"ON\"}}"
        let unicodeCmd = Command.fromJson(UNICODE_CMD_SAMPLE)
        var unicodeDeviceId: String = ""
        match (unicodeCmd) {
            case Command.SetLight(c) => unicodeDeviceId = c.device_id
            case _ => ()
        }
        failures += Demo.check(unicodeDeviceId == "中文", "unicode escape parsed to 中文")
        failures += Demo.check(Command.fromJson(unicodeCmd.toJson()).toJson() == unicodeCmd.toJson(),
            "unicode round-trip stable")

        // ---- 17. 严格性：负 seq 被拒绝 ----
        try {
            let negSeq = "{\"schema_version\":\"0.1-rc1\",\"type\":\"state\",\"device_id\":\"d1\"," +
                "\"boot_id\":\"b1\",\"seq\":-1,\"uptime_ms\":0," +
                "\"sensors\":{\"motion_detected\":false,\"is_bright\":true}," +
                "\"actuators\":{\"light\":{\"reported\":{\"power\":\"OFF\"}}}," +
                "\"control_mode\":\"AUTO\"}"
            let _ = DeviceState.fromJson(negSeq)
            failures += Demo.check(false, "strict: negative seq rejected")
        } catch (e: ContractError) {
            failures += Demo.check(true, "strict: negative seq rejected")
        }

        // ---- 18. STALE 快照 ----
        let STALE_SNAPSHOT_SAMPLE: String =
            "{\"device\":{\"schema_version\":\"0.1-rc1\",\"type\":\"state\",\"device_id\":\"room_node_01\"," +
            "\"boot_id\":\"boot-a1b2c3\",\"seq\":128,\"uptime_ms\":382901," +
            "\"sensors\":{\"motion_detected\":true,\"is_bright\":false}," +
            "\"actuators\":{\"light\":{\"reported\":{\"power\":\"ON\"}}}," +
            "\"control_mode\":\"AUTO\"}," +
            "\"gateway\":{\"availability\":\"STALE\",\"last_state_age_ms\":18420}}"
        let staleSnap = DeviceSnapshot.fromJson(STALE_SNAPSHOT_SAMPLE)
        failures += Demo.check(staleSnap.gateway.availability == Availability.STALE, "Gateway availability=STALE")
        failures += Demo.check(staleSnap.toJson() == STALE_SNAPSHOT_SAMPLE, "STALE DeviceSnapshot round-trip")

        // ---- 19. 严格性：change 事件 from==to 被拒绝（schema oneOf）----
        try {
            let SAME_POWER_EVENT_SAMPLE: String =
                "{\"schema_version\":\"0.1-rc1\",\"type\":\"event\",\"device_id\":\"room_node_01\"," +
                "\"boot_id\":\"boot-a1b2c3\",\"seq\":131,\"uptime_ms\":384250," +
                "\"name\":\"light_reported_changed\"," +
                "\"data\":{\"from\":\"ON\",\"to\":\"ON\"}}"
            let _ = DeviceEvent.fromJson(SAME_POWER_EVENT_SAMPLE)
            failures += Demo.check(false, "strict: change from==to rejected")
        } catch (e: ContractError) {
            failures += Demo.check(true, "strict: change from==to rejected")
        }

        // ---- 20. MockDeviceAdapter：初始状态 ----
        let adapter = MockDeviceAdapter("room_node_01")
        let s0 = adapter.getState("room_node_01")
        failures += Demo.check(s0.device.control_mode == ControlMode.AUTO, "mock: initial mode AUTO")
        failures += Demo.check(s0.device.actuators.light.reported.power == Power.OFF, "mock: initial power OFF")
        failures += Demo.check(s0.gateway.availability == Availability.ONLINE, "mock: initial availability ONLINE")
        failures += Demo.check(s0.device.seq == 0 && s0.device.uptime_ms >= 0, "mock: initial seq/uptime")

        // ---- 21. Mock AUTO 规则：motion && !bright → ON（传感器变化立即重算）----
        adapter.simulateBrightness(false)
        adapter.simulateMotionDetected(true)
        let s1 = adapter.getState("room_node_01")
        failures += Demo.check(s1.device.sensors.motion_detected && !s1.device.sensors.is_bright,
            "mock: sensors motion=true bright=false")
        failures += Demo.check(s1.device.actuators.light.reported.power == Power.ON, "mock: AUTO rule light=ON")
        adapter.simulateMotionDetected(false)
        let s1b = adapter.getState("room_node_01")
        failures += Demo.check(s1b.device.actuators.light.reported.power == Power.OFF, "mock: AUTO rule light=OFF")
        adapter.simulateMotionDetected(true)

        // ---- 22. AUTO 模式下 set_light → FAILED / MODE_CONFLICT ----
        let r1 = adapter.setLight("room_node_01", Power.OFF, "r-auto-conflict")
        failures += Demo.check(r1.toJson().contains("\"status\":\"FAILED\""), "mock: AUTO set_light FAILED")
        failures += Demo.check(r1.toJson().contains("MODE_CONFLICT"), "mock: AUTO set_light MODE_CONFLICT")
        let s1c = adapter.getState("room_node_01")
        failures += Demo.check(s1c.device.actuators.light.reported.power == Power.ON,
            "mock: MODE_CONFLICT does not change light")

        // ---- 23. request_id 幂等：同 ID 同内容 → 返回原结果 ----
        let r2a = adapter.setControlMode("room_node_01", ControlMode.REMOTE, "r-remote")
        failures += Demo.check(r2a.toJson().contains("\"status\":\"SUCCESS\""), "mock: set_control_mode SUCCESS")
        let r2b = adapter.setControlMode("room_node_01", ControlMode.REMOTE, "r-remote")
        failures += Demo.check(r2a.toJson() == r2b.toJson(), "mock: idempotent replay same content")

        // ---- 24. 同 ID 不同内容 → FAILED / REQUEST_ID_CONFLICT ----
        let r3 = adapter.setLight("room_node_01", Power.ON, "r-remote")
        failures += Demo.check(r3.toJson().contains("REQUEST_ID_CONFLICT"), "mock: same id diff content conflict")

        // ---- 25. REMOTE 模式下 set_light 直接执行 ----
        let r4 = adapter.setLight("room_node_01", Power.OFF, "r-remote-off")
        failures += Demo.check(r4.toJson().contains("\"status\":\"SUCCESS\""), "mock: REMOTE set_light SUCCESS")
        let s2 = adapter.getState("room_node_01")
        failures += Demo.check(s2.device.actuators.light.reported.power == Power.OFF, "mock: REMOTE power applied")

        // ---- 26. REMOTE→AUTO：立即按当前传感器重算（motion=true, bright=false → ON）----
        let r5 = adapter.setControlMode("room_node_01", ControlMode.AUTO, "r-back-auto")
        failures += Demo.check(r5.toJson().contains("\"status\":\"SUCCESS\""), "mock: switch to AUTO SUCCESS")
        let s3 = adapter.getState("room_node_01")
        failures += Demo.check(s3.device.control_mode == ControlMode.AUTO, "mock: mode back to AUTO")
        failures += Demo.check(s3.device.actuators.light.reported.power == Power.ON, "mock: REMOTE->AUTO recompute ON")

        // ---- 27. AUTO→REMOTE：保留当时 reported.power ----
        adapter.simulateBrightness(true)
        let s4 = adapter.getState("room_node_01")
        failures += Demo.check(s4.device.actuators.light.reported.power == Power.OFF, "mock: AUTO turned light OFF")
        let r6 = adapter.setControlMode("room_node_01", ControlMode.REMOTE, "r-keep")
        failures += Demo.check(r6.toJson().contains("\"status\":\"SUCCESS\""), "mock: switch to REMOTE SUCCESS")
        let s5 = adapter.getState("room_node_01")
        failures += Demo.check(s5.device.control_mode == ControlMode.REMOTE, "mock: mode REMOTE")
        failures += Demo.check(s5.device.actuators.light.reported.power == Power.OFF, "mock: AUTO->REMOTE keeps OFF")

        // ---- 28. 网络延迟 > 5s → UNKNOWN（状态仍执行）----
        adapter.simulateNetworkDelay(6000)
        let r7 = adapter.setLight("room_node_01", Power.ON, "r-timeout")
        failures += Demo.check(r7.toJson().contains("\"status\":\"UNKNOWN\""), "mock: delay>5s -> UNKNOWN")
        failures += Demo.check(r7.toJson().contains("RESULT_TIMEOUT"), "mock: UNKNOWN carries RESULT_TIMEOUT")
        let s6 = adapter.getState("room_node_01")
        failures += Demo.check(s6.device.actuators.light.reported.power == Power.ON, "mock: timeout still applied power")
        adapter.simulateNetworkDelay(0)

        // ---- 29. 离线 / 在线 ----
        adapter.simulateOffline()
        let s7 = adapter.getState("room_node_01")
        failures += Demo.check(s7.gateway.availability == Availability.OFFLINE, "mock: offline -> OFFLINE")
        let r8 = adapter.setLight("room_node_01", Power.OFF, "r-offline")
        failures += Demo.check(r8.toJson().contains("DEVICE_OFFLINE"), "mock: offline set_light DEVICE_OFFLINE")
        adapter.simulateOnline()
        let s8 = adapter.getState("room_node_01")
        failures += Demo.check(s8.gateway.availability == Availability.ONLINE, "mock: online -> ONLINE")

        // ---- 30. 事件订阅：变化生成对应 DeviceEvent ----
        let recorder = EventRecorder()
        adapter.subscribeEvents("room_node_01", { msg => recorder.record(msg) })
        adapter.simulateBrightness(false)
        adapter.simulateMotionDetected(false)
        failures += Demo.check(recorder.hasName("brightness_changed"), "mock: brightness_changed delivered")
        failures += Demo.check(recorder.hasName("motion_changed"), "mock: motion_changed delivered")
        adapter.unsubscribeEvents("room_node_01")

        // ---- 31. 重启语义：boot_id 变化、seq 重新开始、台账清空 ----
        let bootBefore = s8.device.boot_id
        let seqBefore = s8.device.seq
        adapter.simulateDeviceReboot()
        let s9 = adapter.getState("room_node_01")
        failures += Demo.check(s9.device.boot_id != bootBefore, "mock: reboot changes boot_id")
        failures += Demo.check(s9.device.seq == 1, "mock: reboot restarts seq from 1")
        failures += Demo.check(s9.device.seq < seqBefore, "mock: reboot seq below previous boot")
        failures += Demo.check(s9.device.control_mode == ControlMode.AUTO, "mock: reboot resets mode AUTO")
        let r9 = adapter.setLight("room_node_01", Power.ON, "r-remote")
        failures += Demo.check(!r9.toJson().contains("REQUEST_ID_CONFLICT"), "mock: reboot clears idempotency ledger")

        // ---- 32. 未知设备 ----
        let r10 = adapter.setLight("other_device", Power.ON, "r-x")
        failures += Demo.check(r10.toJson().contains("UNKNOWN_DEVICE"), "mock: unknown device -> UNKNOWN_DEVICE")
        try {
            let _ = adapter.getState("other_device")
            failures += Demo.check(false, "mock: getState unknown device rejected")
        } catch (e: ContractError) {
            failures += Demo.check(true, "mock: getState unknown device rejected")
        }

        return failures
    }
}

/// 事件捕获器：记录订阅收到的 DeviceEvent（供场景 C 事件驱动使用）。
public class EventCapture {
    private let mutex: Mutex = Mutex()
    private var events: ArrayList<DeviceEvent> = ArrayList<DeviceEvent>()

    public init() {}

    public func record(event: DeviceEvent): Unit {
        mutex.lock()
        try {
            events.add(event)
        } finally {
            mutex.unlock()
        }
    }

    public func count(): Int64 {
        mutex.lock()
        try {
            return events.size
        } finally {
            mutex.unlock()
        }
    }

    /// 取最后一个指定名称的事件（如 "motion_changed"）。
    public func lastByName(name: String): Option<DeviceEvent> {
        mutex.lock()
        try {
            var found: Option<DeviceEvent> = None
            for (e in events) {
                if (e.name() == name) {
                    found = Some(e)
                }
            }
            return found
        } finally {
            mutex.unlock()
        }
    }
}

/// 新组件自检：planner / tool / failure / memory / bootstrap。
public class RuntimeCheck {
    public static let EMBEDDED_PROJECT_JSON: String =
        "{\"schema_version\":\"1.0\",\"updated_at\":\"2026-08-21\",\"status\":\"PARTIAL\"," +
        "\"goal\":\"Build a real-device, end-cloud collaborative Agent with verified control, autonomy, recovery and capability evolution.\"," +
        "\"modules\":{\"agent\":{\"path\":\"agent\",\"status\":\"PARTIAL\"," +
        "\"note\":\"contract data models + MockDeviceAdapter verified\"}}," +
        "\"capabilities\":{\"authorized_home_autonomy\":{\"status\":\"TARGET\",\"target\":\"E5\"}}," +
        "\"physical_devices\":[]}"

    public static let EMBEDDED_CURRENT_STATE: String =
        "# 当前状态\n" +
        "> 更新日期：2026-08-21。状态只描述当前证据支持的范围。\n" +
        "## 已完成\n" +
        "- 比赛方向已冻结：真实设备优先，软件仿真不计入核心证据。\n" +
        "- Agent 代码已入库：contract 数据模型 + MockDeviceAdapter。\n" +
        "## 部分完成\n" +
        "- PIR + 光敏 + RGB 实板闭环尚未独立验收。\n" +
        "## 尚未迁入或验证\n" +
        "- 产品 Agent 运行时代码。\n"

    public static func run(): Int64 {
        var failures: Int64 = 0
        let cp = ContextPlanner()

        // ---- 1. 输入分类 ----
        failures += Demo.check(cp.classifyInput("开灯") == InputClass.ExplicitCommand, "classify: 开灯 explicit")
        failures += Demo.check(cp.classifyInput("把灯打开") == InputClass.ExplicitCommand, "classify: 把灯打开 explicit")
        failures += Demo.check(cp.classifyInput("关灯") == InputClass.ExplicitCommand, "classify: 关灯 explicit")
        failures += Demo.check(cp.classifyInput("屋里有点暗") == InputClass.FuzzyRequest, "classify: 屋里有点暗 fuzzy")
        failures += Demo.check(cp.classifyInput("太亮了") == InputClass.FuzzyRequest, "classify: 太亮了 fuzzy")
        failures += Demo.check(cp.classifyInput("motion_changed") == InputClass.AutonomousEvent,
            "classify: motion_changed event")
        failures += Demo.check(cp.classifyInput("事件:brightness_changed") == InputClass.AutonomousEvent,
            "classify: 事件前缀 event")

        // ---- 2. 所需信息 ----
        let riFuzzy = cp.determineRequiredInfo(InputClass.FuzzyRequest, "屋里有点暗")
        failures += Demo.check(riFuzzy.need_state && riFuzzy.need_fresh_state && riFuzzy.need_is_bright,
            "required-info: fuzzy 需新鲜状态 + is_bright")
        let riEvent = cp.determineRequiredInfo(InputClass.AutonomousEvent, "motion_changed")
        failures += Demo.check(riEvent.need_authorization && riEvent.need_motion && riEvent.need_fresh_state,
            "required-info: event 需授权 + motion + 新鲜")
        let riExp = cp.determineRequiredInfo(InputClass.ExplicitCommand, "开灯")
        failures += Demo.check(riExp.need_control_mode && riExp.need_light_reported,
            "required-info: explicit 需模式 + 回读")

        // ---- 3. 任务图结构 ----
        let reg = AgentRuntime.buildRegistry(MockDeviceAdapter("room_node_01"))
        let mem = MemoryPipeline()
        let pol = AutonomyPolicy()
        pol.allow("room_node_01")
        let ids = RequestIds()
        let ctxExp = ExecutionContext(InputClass.ExplicitCommand, "room_node_01", reg, mem,
            FailureRouter(), pol, ids)
        let gExp = TaskPlanner().plan(InputClass.ExplicitCommand, "开灯", riExp, ctxExp)
        failures += Demo.check(gExp.size() == 4, "graph: explicit 4 steps")
        failures += Demo.check(chainOk(gExp), "graph: explicit 依赖链 get_state→ensure_remote→set_light→verify")
        var targetOk = false
        match (ctxExp.target) {
            case Some(p) => targetOk = (p == Power.ON)
            case None => ()
        }
        failures += Demo.check(targetOk, "graph: explicit 目标 ON")

        let ctxEv = ExecutionContext(InputClass.AutonomousEvent, "room_node_01", reg, mem,
            FailureRouter(), pol, RequestIds())
        let gEv = TaskPlanner().plan(InputClass.AutonomousEvent, "motion_changed", riEvent, ctxEv)
        failures += Demo.check(gEv.size() == 6, "graph: event 6 steps")
        failures += Demo.check(firstStep(gEv) == "check_authorization", "graph: event 首步授权检查")

        // ---- 4. ToolRegistry 声明 ----
        failures += Demo.check(reg.count() == 5, "registry: 注册 5 个工具")
        failures += Demo.check(
            reg.has("get_state") && reg.has("get_profile_state") && reg.has("get_env_state") &&
            reg.has("set_light") && reg.has("set_control_mode"),
            "registry: typed/generic reads plus lighting commands")
        var descOk = true
        for (d in reg.list()) {
            if (d.name.size == 0 || d.inputs.size == 0 || d.output.size == 0 || d.verification.size == 0) {
                descOk = false
            }
        }
        failures += Demo.check(descOk, "registry: 每个工具都有输入/输出/风险/验证声明")
        failures += Demo.check(reg.getStateTool().descriptor().risk == RiskLevel.ReadOnly,
            "registry: get_state ReadOnly")
        failures += Demo.check(reg.setLightTool().descriptor().risk == RiskLevel.Medium,
            "registry: set_light Medium")

        // ---- 5. FailureRouter 四类处置 ----
        let router = FailureRouter()
        let rUnknown = router.route(
            ToolExecutionResult.Unknown(ToolExecutionUnknown("x", ToolTimeoutError("timeout"))),
            "set_light", 0, true)
        failures += Demo.check(rUnknown.action == FailureAction.Degrade, "router: UNKNOWN → Degrade")
        failures += Demo.check(rUnknown.reason.contains("UNKNOWN"), "router: UNKNOWN 不推断成败")

        let rMode = router.route(MockDevice.failedResult("x", DeviceErrorCode.MODE_CONFLICT, "conflict"),
            "set_light", 0, false)
        failures += Demo.check(rMode.action == FailureAction.Degrade, "router: MODE_CONFLICT → Degrade")

        let rOfflineA = router.route(MockDevice.failedToolResult("x", ToolErrorCode.DEVICE_OFFLINE, "off"),
            "set_light", 0, true)
        failures += Demo.check(rOfflineA.action == FailureAction.Abort, "router: OFFLINE 自治 → Abort")
        let rOfflineE = router.route(MockDevice.failedToolResult("x", ToolErrorCode.DEVICE_OFFLINE, "off"),
            "set_light", 0, false)
        failures += Demo.check(rOfflineE.action == FailureAction.EscalateToHuman, "router: OFFLINE 明确指令 → Escalate")

        let rRouting = router.route(MockDevice.failedToolResult("x", ToolErrorCode.ROUTING_ERROR, "route"),
            "set_light", 0, false)
        failures += Demo.check(rRouting.action == FailureAction.Retry, "router: ROUTING_ERROR → Retry")

        let rAct = router.route(MockDevice.failedResult("x", DeviceErrorCode.ACTUATOR_ERROR, "act"),
            "set_light", 0, false)
        failures += Demo.check(rAct.action == FailureAction.Retry, "router: ACTUATOR_ERROR 首试 → Retry")
        let rAct2 = router.route(MockDevice.failedResult("x", DeviceErrorCode.ACTUATOR_ERROR, "act"),
            "set_light", 1, false)
        failures += Demo.check(rAct2.action == FailureAction.EscalateToHuman, "router: ACTUATOR_ERROR 重试后 → Escalate")

        let rId = router.route(MockDevice.failedResult("x", DeviceErrorCode.REQUEST_ID_CONFLICT, "id"),
            "set_light", 0, false)
        failures += Demo.check(rId.action == FailureAction.Abort, "router: REQUEST_ID_CONFLICT → Abort")

        let rStaleA = router.route(MockDevice.failedToolResult("x", ToolErrorCode.STALE_STATE, "stale"),
            "get_state", 0, true)
        failures += Demo.check(rStaleA.action == FailureAction.Abort, "router: STALE 自治 → Abort")
        let rStaleE = router.route(MockDevice.failedToolResult("x", ToolErrorCode.STALE_STATE, "stale"),
            "get_state", 0, false)
        failures += Demo.check(rStaleE.action == FailureAction.Degrade, "router: STALE 明确指令 → Degrade")

        // ---- 6. MemoryPipeline ----
        mem.record(SemanticEvent(1, "user", "device:room_node_01", EvidenceLevel.E0, "开灯"))
        mem.record(SemanticEvent(2, "tool:get_state", "device:room_node_01", EvidenceLevel.E1, "snapshot"))
        mem.record(SemanticEvent(3, "tool:get_state", "device:room_node_02", EvidenceLevel.E1, "snapshot"))
        failures += Demo.check(mem.count() == 3, "memory: 记录 3 条")
        failures += Demo.check(mem.byScope("device:room_node_01").size == 2, "memory: byScope 查询")
        failures += Demo.check(mem.bySource("tool:get_state").size == 2, "memory: bySource 查询")
        failures += Demo.check(mem.latest().isSome(), "memory: latest")
        failures += Demo.check(
            EvidenceLevel.fromString("E5").isSome() && EvidenceLevel.fromString("E9").isNone(),
            "memory: E0-E5 严格解析")

        // ---- 7. BootstrapContext ----
        let boot = BootstrapContext(RuntimeCheck.EMBEDDED_PROJECT_JSON, RuntimeCheck.EMBEDDED_CURRENT_STATE)
        failures += Demo.check(boot.facts.goal.contains("real-device"), "bootstrap: goal 加载")
        failures += Demo.check(boot.facts.repo_status == "PARTIAL", "bootstrap: repo status")
        failures += Demo.check(boot.facts.agent_status == "PARTIAL", "bootstrap: agent status")
        failures += Demo.check(boot.facts.auth_home_status == "TARGET", "bootstrap: 自治能力状态")
        failures += Demo.check(boot.facts.default_device_id == "room_node_01", "bootstrap: 默认设备 id")
        failures += Demo.check(boot.facts.state_summary.contains("已完成"), "bootstrap: CURRENT_STATE 摘要")

        let logicalBoot = BootstrapContext(
            "{\"physical_devices\":[{\"id\":\"A01\",\"logical_device_id\":\"room_node_01\"}]}",
            ""
        )
        failures += Demo.check(logicalBoot.facts.default_device_id == "room_node_01",
            "bootstrap: logical_device_id 优先于资产 id")

        let idA = RequestIds()
        let idB = RequestIds()
        failures += Demo.check(idA.next("light") != idB.next("light"),
            "request_id: 不同生成器首个 ID 不碰撞")

        // 从文件加载（尽力而为：路径与 cwd 相关，不硬断言）
        let fromFile = BootstrapContext.fromFiles("book/project.json", "book/CURRENT_STATE.md")
        match (fromFile) {
            case Some(b) =>
                failures += Demo.check(b.facts.goal.size > 0, "bootstrap: fromFiles 加载成功（book/ 相对路径）")
            case None =>
                failures += Demo.check(true, "bootstrap: fromFiles 未找到 book/ 文件（cwd 相关，跳过）")
        }

        return failures
    }

    private static func chainOk(g: TaskGraph): Bool {
        let expected = ["get_state", "ensure_remote", "set_light", "verify_light"]
        if (g.size() != expected.size) {
            return false
        }
        for (i in 0..expected.size) {
            if (g.steps[i].id != expected[i]) {
                return false
            }
        }
        return true
    }

    private static func firstStep(g: TaskGraph): String {
        if (g.size() == 0) {
            return ""
        }
        return g.steps[0].id
    }
}

/// 三种场景端到端演示（契约第 18 节）。
public class Scenarios {
    public static func runAll(): Int64 {
        var failures: Int64 = 0
        failures += scenarioA()
        failures += scenarioB()
        failures += scenarioC()
        return failures
    }

    private static func isCompleted(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.Completed => true
            case _ => false
        }
    }

    private static func isCompletedWithWarning(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.CompletedWithWarning(_) => true
            case _ => false
        }
    }

    private static func isNoOp(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.NoOp(_) => true
            case _ => false
        }
    }

    private static func isClarified(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.Clarified(_) => true
            case _ => false
        }
    }

    private static func isEscalated(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.Escalated(_) => true
            case _ => false
        }
    }

    // ------------------------------------------------------------------
    // 场景 A：明确指令「开灯」：get_state → [若 AUTO set_control_mode(REMOTE)]
    //         → set_light → 验证
    // ------------------------------------------------------------------
    private static func scenarioA(): Int64 {
        var failures: Int64 = 0
        println("========== 场景 A：明确指令「开灯」 ==========")
        let adapter = MockDeviceAdapter("room_node_01") // 初始 AUTO / OFF / ONLINE
        let mem = MemoryPipeline()
        let pol = AutonomyPolicy()
        pol.allow("room_node_01")

        let oA = AgentRuntime.handle(adapter, InputClass.ExplicitCommand, "开灯", "room_node_01", pol, mem, "A")
        let sA = adapter.getState("room_node_01")
        failures += Demo.check(isCompleted(oA), "A: outcome Completed")
        failures += Demo.check(sA.device.actuators.light.reported.power == Power.ON, "A: light ON")
        failures += Demo.check(sA.device.control_mode == ControlMode.REMOTE, "A: mode REMOTE")
        failures += Demo.check(mem.count() >= 4, "A: 记忆已记录语义事件")
        println()

        println("========== 场景 A2：明确指令「关灯」（反向） ==========")
        let oA2 = AgentRuntime.handle(adapter, InputClass.ExplicitCommand, "关灯", "room_node_01", pol, mem, "A2")
        let sA2 = adapter.getState("room_node_01")
        failures += Demo.check(isCompleted(oA2), "A2: outcome Completed")
        failures += Demo.check(sA2.device.actuators.light.reported.power == Power.OFF, "A2: light OFF")
        println()

        println("========== 场景 A3：明确指令 + 设备 OFFLINE → 升级人工 ==========")
        adapter.simulateOffline()
        let oA3 = AgentRuntime.handle(adapter, InputClass.ExplicitCommand, "开灯", "room_node_01", pol, mem, "A3")
        failures += Demo.check(isEscalated(oA3), "A3: OFFLINE 明确指令 → Escalated")
        adapter.simulateOnline()
        println()
        return failures
    }

    // ------------------------------------------------------------------
    // 场景 B：模糊需求「屋里暗」：get_state(检查 FRESH) → 读 is_bright
    //         → 决策（暗则开灯 / 亮则澄清）→ 执行
    // ------------------------------------------------------------------
    private static func scenarioB(): Int64 {
        var failures: Int64 = 0
        println("========== 场景 B：模糊需求「屋里有点暗」 ==========")
        let adapter = MockDeviceAdapter("room_node_01") // 初始 AUTO / is_bright=true / OFF
        let mem = MemoryPipeline()
        let pol = AutonomyPolicy()
        pol.allow("room_node_01")

        // B1：环境亮 → 澄清（不动作）
        let oB1 = AgentRuntime.handle(adapter, InputClass.FuzzyRequest, "屋里有点暗", "room_node_01", pol, mem, "B1")
        let sB1 = adapter.getState("room_node_01")
        failures += Demo.check(isClarified(oB1), "B1: 亮 → Clarified（澄清）")
        failures += Demo.check(sB1.device.actuators.light.reported.power == Power.OFF, "B1: 不动作")
        println()

        // B2：变暗 → 开灯（先切 REMOTE 再 set_light）
        adapter.simulateBrightness(false) // is_bright=false；AUTO 规则（motion=false）→ 灯保持 OFF
        let oB2 = AgentRuntime.handle(adapter, InputClass.FuzzyRequest, "屋里有点暗", "room_node_01", pol, mem, "B2")
        let sB2 = adapter.getState("room_node_01")
        failures += Demo.check(isCompleted(oB2), "B2: 暗 → Completed")
        failures += Demo.check(sB2.device.actuators.light.reported.power == Power.ON, "B2: light ON")
        failures += Demo.check(sB2.device.control_mode == ControlMode.REMOTE, "B2: mode REMOTE")
        println()

        // B3：设备 OFFLINE → 不得自治（升级人工，灯不变）
        adapter.simulateOffline()
        let oB3 = AgentRuntime.handle(adapter, InputClass.FuzzyRequest, "屋里有点暗", "room_node_01", pol, mem, "B3")
        let sB3 = adapter.getState("room_node_01")
        failures += Demo.check(isEscalated(oB3), "B3: OFFLINE 模糊需求 → Escalated（不自治）")
        failures += Demo.check(sB3.device.actuators.light.reported.power == Power.ON, "B3: 灯状态不变")
        adapter.simulateOnline()
        println()
        return failures
    }

    // ------------------------------------------------------------------
    // 场景 C：事件驱动 motion_changed：检查授权 → get_state → 决策 → 必要时执行
    // ------------------------------------------------------------------
    private static func scenarioC(): Int64 {
        var failures: Int64 = 0
        println("========== 场景 C：事件驱动 motion_changed ==========")

        // C1：AUTO 模式下 motion=true → 本地规则已亮灯，Agent 不越权（NoOp）
        let adapter = MockDeviceAdapter("room_node_01") // AUTO / bright=true / motion=false / OFF
        let mem = MemoryPipeline()
        let pol = AutonomyPolicy()
        pol.allow("room_node_01")
        let capture = EventCapture()
        adapter.subscribeEvents("room_node_01", { msg => capture.record(msg) })
        adapter.simulateBrightness(false) // is_bright=false
        adapter.simulateMotionDetected(true) // AUTO 规则 → 灯 ON（LOCAL_AUTO）
        let ev1 = capture.lastByName("motion_changed")
        var oC1: RunOutcome = RunOutcome.Aborted("event not captured")
        match (ev1) {
            case Some(e) =>
                oC1 = AgentRuntime.handleEvent(adapter, e, "room_node_01", pol, mem, "C1")
            case None => ()
        }
        let sC1 = adapter.getState("room_node_01")
        failures += Demo.check(capture.count() > 0, "C1: 事件订阅捕获 motion_changed")
        failures += Demo.check(isNoOp(oC1), "C1: AUTO 已满足 → NoOp（不越权 set_light）")
        failures += Demo.check(sC1.device.actuators.light.reported.power == Power.ON, "C1: 灯 ON（本地规则）")
        failures += Demo.check(sC1.device.control_mode == ControlMode.AUTO, "C1: 模式保持 AUTO")
        println()

        // C2：REMOTE 模式下事件触发 → Agent 自治开灯
        let _ = adapter.setControlMode("room_node_01", ControlMode.REMOTE, "c2-mode")
        let _ = adapter.setLight("room_node_01", Power.OFF, "c2-off")
        adapter.simulateMotionDetected(false) // motion_changed true→false
        adapter.simulateMotionDetected(true) // motion_changed false→true（REMOTE：无本地规则，灯保持 OFF）
        let ev2 = capture.lastByName("motion_changed")
        var oC2: RunOutcome = RunOutcome.Aborted("event not captured")
        match (ev2) {
            case Some(e) =>
                oC2 = AgentRuntime.handleEvent(adapter, e, "room_node_01", pol, mem, "C2")
            case None => ()
        }
        let sC2 = adapter.getState("room_node_01")
        failures += Demo.check(isCompleted(oC2), "C2: REMOTE 事件 → Completed")
        failures += Demo.check(sC2.device.actuators.light.reported.power == Power.ON, "C2: light ON（Agent 自治）")
        println()

        // C3：命令结果 UNKNOWN（延迟>5s）→ 不推断成败，经 get_state 回读确认
        let adapter3 = MockDeviceAdapter("room_node_01") // AUTO / bright=true / OFF
        let mem3 = MemoryPipeline()
        adapter3.simulateBrightness(false)
        let _ = adapter3.setControlMode("room_node_01", ControlMode.REMOTE, "c3-mode")
        adapter3.simulateNetworkDelay(6000) // > 5s → set_light 返回 UNKNOWN（命令本身已执行）
        let capture3 = EventCapture()
        adapter3.subscribeEvents("room_node_01", { msg => capture3.record(msg) })
        adapter3.simulateMotionDetected(true) // motion_changed false→true（REMOTE：灯保持 OFF）
        let ev3 = capture3.lastByName("motion_changed")
        var oC3: RunOutcome = RunOutcome.Aborted("event not captured")
        match (ev3) {
            case Some(e) =>
                oC3 = AgentRuntime.handleEvent(adapter3, e, "room_node_01", pol, mem3, "C3")
            case None => ()
        }
        let sC3 = adapter3.getState("room_node_01")
        failures += Demo.check(isCompletedWithWarning(oC3),
            "C3: UNKNOWN 后回读确认 → CompletedWithWarning")
        failures += Demo.check(sC3.device.actuators.light.reported.power == Power.ON, "C3: 灯 ON（命令已执行）")
        adapter3.simulateNetworkDelay(0)
        adapter3.unsubscribeEvents("room_node_01")
        adapter.unsubscribeEvents("room_node_01")
        println()
        return failures
    }
}

/// 未实现请求级 Token/授权前，Harmony relay 只能作为显式的本机诊断入口。
public class RelayAdmission {
    public static func isExplicitlyEnabled(value: String): Bool {
        return value.trimAscii() == "true"
    }

    public static func isLoopback(host: String): Bool {
        return host.trimAscii() == "127.0.0.1"
    }

    public static func canStart(enableValue: String, host: String): Bool {
        return isExplicitlyEnabled(enableValue) && isLoopback(host)
    }
}

/// 真实 Gateway 的显式 CLI。无参数路径仍只运行原 Mock 自检。
public class RealCli {
    private static let DEFAULT_BASE_URL: String = "http://127.0.0.1:8787"
    private static let DEFAULT_DEVICE_ID: String = "room_node_01"

    public static func run(args: Array<String>): Int64 {
        if (args.size == 0) {
            return usage()
        }
        match (args[0]) {
            case "--real-state" => return runState(args)
            case "--real-events" => return runEvents(args)
            case "--real-command" => return runCommand(args)
            case "--diagnostic-request-id" => return runRequestIdSample(args)
            case "--serve-relay" => return runRelay(args)
            case _ => return usage()
        }
    }

    /// 启动只绑定 loopback 的诊断 relay；正式产品请求必须使用 --serve。
    private static func runRelay(args: Array<String>): Int64 {
        if (args.size > 2) {
            return usage()
        }
        let enableValue = envOr("JBG_AGENT_UNSAFE_RELAY_ENABLE", "")
        if (!RelayAdmission.isExplicitlyEnabled(enableValue)) {
            println("diagnostic relay is disabled; set JBG_AGENT_UNSAFE_RELAY_ENABLE=true explicitly")
            return 2
        }
        let host = envOr("JBG_AGENT_API_ADDR", "127.0.0.1")
        if (!RelayAdmission.isLoopback(host)) {
            println("diagnostic relay must bind exactly 127.0.0.1 until request authorization is implemented")
            return 2
        }
        if (envOr("GATEWAY_API_TOKEN", "").isEmpty()) {
            println("GATEWAY_API_TOKEN is required in diagnostic relay mode")
            return 2
        }
        let deviceId = if (args.size == 2) { args[1] } else { defaultDeviceId() }
        let adapter = buildAdapter()
        adapter.requireAgentControlOwner()
        let portText = envOr("JBG_AGENT_API_PORT", "8080")
        let port = try {
            UInt16.parse(portText)
        } catch (_: Exception) {
            println("agent HTTP API port must be a number in 1..65535")
            return 2
        }
        if (port == 0) {
            println("agent HTTP API port must be in 1..65535")
            return 2
        }
        let server = AgentHttpApiServer(adapter, deviceId, host: host, port: port)
        println("diagnostic relay listening on http://${host}:${port.toString()} device=${deviceId}")
        println("warning: local compatibility API only; use --serve for the Product Agent")
        println("upstream Gateway base: " + envOr("JBG_GATEWAY_BASE_URL", DEFAULT_BASE_URL))
        println("press Ctrl+C to stop")
        server.serve()
        return 0
    }

    private static func runState(args: Array<String>): Int64 {
        if (args.size > 2) {
            return usage()
        }
        let deviceId = if (args.size == 2) { args[1] } else { defaultDeviceId() }
        let snapshot = buildAdapter().getState(deviceId)
        println(snapshot.toJson())
        return 0
    }

    private static func runEvents(args: Array<String>): Int64 {
        if (args.size > 2) {
            return usage()
        }
        let deviceId = if (args.size == 2) { args[1] } else { defaultDeviceId() }
        let adapter = buildAdapter()
        println(adapter.getState(deviceId).toJson())
        adapter.subscribeEvents(deviceId, { event: DeviceEvent => println(event.toJson()) })
        println("event subscription active; press Ctrl+C to stop")
        while (true) {
            sleep(Duration.second)
        }
        return 0
    }

    private static func runCommand(args: Array<String>): Int64 {
        if (args.size < 2 || args.size > 3) {
            return usage()
        }
        let input = args[1]
        var text: String = ""
        if (input == "开灯" || input == "open-light") {
            text = "开灯"
        } else if (input == "关灯" || input == "close-light") {
            text = "关灯"
        } else {
            println("real command must be 开灯/关灯 or open-light/close-light")
            return 2
        }
        let deviceId = if (args.size == 3) { args[2] } else { defaultDeviceId() }
        let adapter = buildAdapter()
        adapter.requireAgentControlOwner()
        let policy = AutonomyPolicy()
        policy.allow(deviceId)
        let memory = MemoryPipeline()
        let outcome = AgentRuntime.handle(
            adapter,
            InputClass.ExplicitCommand,
            text,
            deviceId,
            policy,
            memory,
            "REAL"
        )
        println("FINAL_OUTCOME=" + outcome.describe())
        var finalStateAvailable = false
        try {
            let finalState = adapter.getState(deviceId)
            println("FINAL_STATE=" + finalState.toJson())
            finalStateAvailable = true
        } catch (e: Exception) {
            println("FINAL_STATE=UNKNOWN")
            println("FINAL_WARNING=planner outcome preserved; final state readback failed: ${e.message}")
        }
        if (!finalStateAvailable) {
            // Planner may already have completed its own verification. Preserve that
            // outcome for diagnosis, but use a non-zero exit for the later uncertainty.
            return 2
        }
        match (outcome) {
            case RunOutcome.Completed => return 0
            case RunOutcome.CompletedWithWarning(_) => return 0
            case RunOutcome.NoOp(_) => return 0
            case _ => return 2
        }
    }

    private static func runRequestIdSample(args: Array<String>): Int64 {
        if (args.size != 1) {
            return usage()
        }
        println(RequestIds().next("process"))
        return 0
    }

    private static func buildAdapter(): RealGatewayAdapter {
        return RealGatewayAdapter(
            baseUrl: envOr("JBG_GATEWAY_BASE_URL", DEFAULT_BASE_URL),
            bearerToken: envOr("GATEWAY_API_TOKEN", "")
        )
    }

    private static func defaultDeviceId(): String {
        return envOr("JBG_DEVICE_ID", DEFAULT_DEVICE_ID)
    }

    private static func envOr(name: String, fallback: String): String {
        match (getVariable(name)) {
            case Some(value) =>
                if (!value.trimAscii().isEmpty()) {
                    return value.trimAscii()
                }
                return fallback
            case None => return fallback
        }
    }

    private static func usage(): Int64 {
        println("usage:")
        println("  agent.exe --real-state [device_id]")
        println("  agent.exe --real-events [device_id]")
        println("  agent.exe --real-command <开灯|关灯|open-light|close-light> [device_id]")
        println("  agent.exe --serve [bind_host] [port]")
        println("  agent.exe --serve-relay [device_id]")
        println("env: JBG_GATEWAY_BASE_URL, JBG_DEVICE_ID, GATEWAY_API_TOKEN")
        println("     Product Agent: JBG_AGENT_API_TOKEN, JBG_AGENT_BIND_HOST, JBG_AGENT_PORT")
        println("     diagnostic relay: JBG_AGENT_UNSAFE_RELAY_ENABLE, JBG_AGENT_API_ADDR, JBG_AGENT_API_PORT")
        return 2
    }
}

private func runMockChecks(): Int64 {
    var failures: Int64 = 0
    failures += Demo.check(!RelayAdmission.canStart("", "127.0.0.1"),
        "relay admission: disabled by default")
    failures += Demo.check(RelayAdmission.canStart("true", "127.0.0.1"),
        "relay admission: explicit loopback opt-in")
    failures += Demo.check(!RelayAdmission.canStart("true", "0.0.0.0"),
        "relay admission: non-loopback rejected")
    failures += SelfCheck.run()
    failures += RuntimeCheck.run()
    failures += Scenarios.runAll()
    println("----")
    if (failures == 0) {
        println("ALL CHECKS PASSED (0 failures)")
        return 0
    }
    println("${failures} CHECK(S) FAILED")
    return failures
}

main(args: Array<String>): Int64 {
    if (args.size == 0) {
        return runMockChecks()
    }
    try {
        if (args[0] == "--serve") {
            return ProductAgentServiceCli.run(args)
        }
        return RealCli.run(args)
    } catch (e: Exception) {
        println("agent operation failed: ${e.message}")
        return 2
    }
}
