// state.cj —— DeviceState 及子结构（agent.contract 包）
//
// 对应契约第 4 节（DeviceState）：
//   sensors.motion_detected : PIR 当前是否触发（不得解释为「房间持续有人」）
//   sensors.is_bright       : 环境明/暗二值（无可靠 lux，禁止伪造 lux）
//   actuators.light.reported.power : 固件维护的灯输出状态（仅软件层确认）
//   control_mode            : AUTO / REMOTE
//
// DeviceState 不含 online 字段（契约第 5 节：在线性由 Gateway 计算）。

package agent.contract

import agent.internal.*

/// 传感器状态：PIR 触发 + 明暗二值。
public struct SensorState {
    public let motion_detected: Bool
    public let is_bright: Bool

    public init(motion_detected: Bool, is_bright: Bool) {
        this.motion_detected = motion_detected
        this.is_bright = is_bright
    }

    public func toValue(): JsonValue {
        return JObject([
            ("motion_detected", JBool(motion_detected)),
            ("is_bright", JBool(is_bright))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): SensorState {
        let fields = JsonUtil.expectObject(v, "SensorState")
        JsonUtil.rejectUnknown(fields, ["motion_detected", "is_bright"], "SensorState")
        return SensorState(
            JsonUtil.expectBool(JsonUtil.require(fields, "motion_detected", "SensorState"), "motion_detected"),
            JsonUtil.expectBool(JsonUtil.require(fields, "is_bright", "SensorState"), "is_bright")
        )
    }

    public static func fromJson(json: String): SensorState {
        return SensorState.fromValue(JsonUtil.parse(json))
    }
}

/// 灯 reported 状态：仅含 power。
public struct LightReportedState {
    public let power: Power

    public init(power: Power) {
        this.power = power
    }

    public func toValue(): JsonValue {
        return JObject([
            ("power", JString(power.toString()))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): LightReportedState {
        let fields = JsonUtil.expectObject(v, "LightReportedState")
        JsonUtil.rejectUnknown(fields, ["power"], "LightReportedState")
        return LightReportedState(
            EnumParser.power(JsonUtil.require(fields, "power", "LightReportedState"), "power")
        )
    }

    public static func fromJson(json: String): LightReportedState {
        return LightReportedState.fromValue(JsonUtil.parse(json))
    }
}

/// actuators.light 节点：{ "reported": LightReportedState }。
public struct LightState {
    public let reported: LightReportedState

    public init(reported: LightReportedState) {
        this.reported = reported
    }

    public func toValue(): JsonValue {
        return JObject([
            ("reported", reported.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): LightState {
        let fields = JsonUtil.expectObject(v, "LightState")
        JsonUtil.rejectUnknown(fields, ["reported"], "LightState")
        return LightState(
            LightReportedState.fromValue(JsonUtil.require(fields, "reported", "LightState"))
        )
    }

    public static func fromJson(json: String): LightState {
        return LightState.fromValue(JsonUtil.parse(json))
    }
}

/// 执行器状态：当前只有 light。
public struct ActuatorState {
    public let light: LightState

    public init(light: LightState) {
        this.light = light
    }

    public func toValue(): JsonValue {
        return JObject([
            ("light", light.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ActuatorState {
        let fields = JsonUtil.expectObject(v, "ActuatorState")
        JsonUtil.rejectUnknown(fields, ["light"], "ActuatorState")
        return ActuatorState(
            LightState.fromValue(JsonUtil.require(fields, "light", "ActuatorState"))
        )
    }

    public static func fromJson(json: String): ActuatorState {
        return ActuatorState.fromValue(JsonUtil.parse(json))
    }
}

/// DeviceState：Device -> Gateway 的状态上报（含公共消息头字段）。
/// 不含 online / availability —— 在线性由 Gateway 层计算（契约第 5 节）。
public struct DeviceState {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let sensors: SensorState
    public let actuators: ActuatorState
    public let control_mode: ControlMode

    public init(
        device_id: String,
        boot_id: String,
        seq: Int64,
        uptime_ms: Int64,
        sensors: SensorState,
        actuators: ActuatorState,
        control_mode: ControlMode
    ) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.sensors = sensors
        this.actuators = actuators
        this.control_mode = control_mode
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_STATE)),
            ("device_id", JString(device_id)),
            ("boot_id", JString(boot_id)),
            ("seq", JInt(seq)),
            ("uptime_ms", JInt(uptime_ms)),
            ("sensors", sensors.toValue()),
            ("actuators", actuators.toValue()),
            ("control_mode", JString(control_mode.toString()))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): DeviceState {
        let fields = JsonUtil.expectObject(v, "DeviceState")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms",
             "sensors", "actuators", "control_mode"],
            "DeviceState")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "DeviceState")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_STATE, "DeviceState")
        return DeviceState(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "DeviceState"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "DeviceState"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "DeviceState"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "DeviceState"),
            SensorState.fromValue(JsonUtil.require(fields, "sensors", "DeviceState")),
            ActuatorState.fromValue(JsonUtil.require(fields, "actuators", "DeviceState")),
            EnumParser.controlMode(JsonUtil.require(fields, "control_mode", "DeviceState"), "control_mode")
        )
    }

    public static func fromJson(json: String): DeviceState {
        return DeviceState.fromValue(JsonUtil.parse(json))
    }
}
