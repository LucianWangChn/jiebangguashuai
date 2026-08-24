// env_state.cj —— 通用环境传感快照（agent.contract 包）
//
// 对应 env-sensing-contract.md v0.2-env-draft1。这里只表达应用层摄氏温度与
// 相对湿度语义，不绑定传感器型号、总线、无线角色或云映射。
// 与 0.1-rc1 灯光 DeviceState 并存，不修改其冻结形状。

package agent.contract

import agent.internal.*

public struct EnvSensorState {
    public let temperature: Float64
    public let humidity: Float64

    public init(temperature: Float64, humidity: Float64) {
        this.temperature = temperature
        this.humidity = humidity
    }

    public func toValue(): JsonValue {
        return JObject([
            ("temperature", JDouble(temperature)),
            ("humidity", JDouble(humidity))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): EnvSensorState {
        let fields = JsonUtil.expectObject(v, "EnvSensorState")
        JsonUtil.rejectUnknown(fields, ["temperature", "humidity"], "EnvSensorState")
        let temperature = JsonUtil.expectNumber(
            JsonUtil.require(fields, "temperature", "EnvSensorState"), "temperature")
        let humidity = JsonUtil.expectNumber(
            JsonUtil.require(fields, "humidity", "EnvSensorState"), "humidity")
        if (temperature < -40.0 || temperature > 125.0) {
            throw ContractError("EnvSensorState: temperature must be in -40..125")
        }
        if (humidity < 0.0 || humidity > 100.0) {
            throw ContractError("EnvSensorState: humidity must be in 0..100")
        }
        return EnvSensorState(temperature, humidity)
    }
}

public struct EnvDeviceState {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let sensors: EnvSensorState

    public init(
        device_id: String,
        boot_id: String,
        seq: Int64,
        uptime_ms: Int64,
        sensors: EnvSensorState
    ) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.sensors = sensors
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString("0.2-env-draft1")),
            ("type", JString("state")),
            ("device_id", JString(device_id)),
            ("boot_id", JString(boot_id)),
            ("seq", JInt(seq)),
            ("uptime_ms", JInt(uptime_ms)),
            ("sensors", sensors.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): EnvDeviceState {
        let fields = JsonUtil.expectObject(v, "EnvDeviceState")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms", "sensors"],
            "EnvDeviceState")
        JsonUtil.expectConstString(fields, "schema_version", "0.2-env-draft1", "EnvDeviceState")
        JsonUtil.expectConstString(fields, "type", "state", "EnvDeviceState")
        let deviceId = JsonUtil.expectString(
            JsonUtil.require(fields, "device_id", "EnvDeviceState"), "device_id")
        let bootId = JsonUtil.expectString(
            JsonUtil.require(fields, "boot_id", "EnvDeviceState"), "boot_id")
        if (deviceId.isEmpty() || deviceId.size > 128) {
            throw ContractError("EnvDeviceState: device_id must be 1..128 characters")
        }
        if (bootId.isEmpty() || bootId.size > 128) {
            throw ContractError("EnvDeviceState: boot_id must be 1..128 characters")
        }
        return EnvDeviceState(
            deviceId,
            bootId,
            JsonUtil.expectNonNegInt(fields, "seq", "EnvDeviceState"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "EnvDeviceState"),
            EnvSensorState.fromValue(JsonUtil.require(fields, "sensors", "EnvDeviceState"))
        )
    }

    public static func fromJson(json: String): EnvDeviceState {
        return EnvDeviceState.fromValue(JsonUtil.parse(json))
    }
}

/// 环境节点快照：状态 + Gateway 新鲜度。
public struct EnvDeviceSnapshot {
    public let device: EnvDeviceState
    public let gateway: GatewayState

    public init(device: EnvDeviceState, gateway: GatewayState) {
        this.device = device
        this.gateway = gateway
    }

    public func toValue(): JsonValue {
        return JObject([
            ("device", device.toValue()),
            ("gateway", gateway.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): EnvDeviceSnapshot {
        let fields = JsonUtil.expectObject(v, "EnvDeviceSnapshot")
        JsonUtil.rejectUnknown(fields, ["device", "gateway"], "EnvDeviceSnapshot")
        return EnvDeviceSnapshot(
            EnvDeviceState.fromValue(JsonUtil.require(fields, "device", "EnvDeviceSnapshot")),
            GatewayState.fromValue(JsonUtil.require(fields, "gateway", "EnvDeviceSnapshot"))
        )
    }

    public static func fromJson(json: String): EnvDeviceSnapshot {
        return EnvDeviceSnapshot.fromValue(JsonUtil.parse(json))
    }
}
