// main.cj —— Agent 自检入口（agent 包）
//
// 用途：
//   1) 演示 agent.contract 包中 Device Contract v0.1-rc1 数据模型的用法；
//   2) 用契约文档第 4/7/9/10/12/15/16 节中的样例 JSON 做 fromJson -> toJson 往返自检；
//   3) 验证严格性：非法枚举值 / 未知字段 / 错误 schema_version 必须抛 ContractError；
//   4) 验证 agent.adapter 包 MockDeviceAdapter 的全部模拟行为
//      （AUTO 规则 / MODE_CONFLICT / REMOTE 控制 / 模式切换 / 幂等 /
//       网络延迟与 UNKNOWN / 心跳可用性 / 事件订阅 / 重启语义）。
//
// 运行：任何断言失败时退出码非 0。构建方式见 build.ps1（本机非 ASCII 路径
// 下 cjpm 不可用，使用等价 cjc 三步构建）。

package agent

import agent.contract.*
import agent.internal.*
import agent.adapter.*
import std.collection.*
import std.sync.*

/// 事件记录器：线程安全地记录订阅收到的消息（供 Mock 适配器自检使用）。
public class EventRecorder {
    private let mutex: Mutex
    private var names: ArrayList<String> = ArrayList<String>()

    public init() {
        mutex = Mutex()
    }

    public func record(msg: AdapterMessage) {
        mutex.lock()
        try {
            match (msg) {
                case AdapterMessage.Event(ev) => names.add(ev.name())
                case AdapterMessage.State(_) => ()
            }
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

main(): Int64 {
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

    println("----")
    if (failures == 0) {
        println("ALL CHECKS PASSED (${failures} failures)")
        return 0
    }
    println("${failures} CHECK(S) FAILED")
    return failures
}
