// snapshot.cj —— GatewayState 与 DeviceSnapshot（agent.contract 包）
//
// 对应契约第 5 节与 15.1 节：
//   get_state(device_id) -> DeviceSnapshot
//   DeviceSnapshot = { "device": DeviceState, "gateway": GatewayState }
//   GatewayState   = { "availability": ONLINE|STALE|OFFLINE, "last_state_age_ms": int, "received_at"?: string }
//
// 注意：DeviceState 本身不含 online 字段；availability 由 Gateway 按
// last_state_age_ms（<=15000 ONLINE，>15000 STALE，明确断开 OFFLINE）计算。

package agent.contract

import agent.internal.*
import std.collection.*

/// Gateway 层状态：设备可用性 + 状态新鲜度。
public struct GatewayState {
    public let availability: Availability
    public let last_state_age_ms: Int64
    /// 收到最后一次 DeviceState 的时间（RFC3339/ISO-8601 字符串，可选）。
    public let received_at: Option<String>

    public init(availability: Availability, last_state_age_ms: Int64, received_at: Option<String>) {
        this.availability = availability
        this.last_state_age_ms = last_state_age_ms
        this.received_at = received_at
    }

    public func toValue(): JsonValue {
        var pairs = ArrayList<(String, JsonValue)>()
        pairs.add(("availability", JString(availability.toString())))
        pairs.add(("last_state_age_ms", JInt(last_state_age_ms)))
        match (received_at) {
            case Some(t) => pairs.add(("received_at", JString(t)))
            case None => ()
        }
        return JObject(pairs.toArray())
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): GatewayState {
        let fields = JsonUtil.expectObject(v, "GatewayState")
        JsonUtil.rejectUnknown(fields, ["availability", "last_state_age_ms", "received_at"], "GatewayState")
        var received_at: Option<String> = None
        match (JsonUtil.optional(fields, "received_at")) {
            case Some(tv) => received_at = Some(JsonUtil.expectString(tv, "received_at"))
            case None => ()
        }
        return GatewayState(
            EnumParser.availability(JsonUtil.require(fields, "availability", "GatewayState"), "availability"),
            JsonUtil.expectNonNegInt(fields, "last_state_age_ms", "GatewayState"),
            received_at
        )
    }

    public static func fromJson(json: String): GatewayState {
        return GatewayState.fromValue(JsonUtil.parse(json))
    }
}

/// DeviceSnapshot：get_state Tool 的返回 —— 设备状态 + Gateway 可用性。
public struct DeviceSnapshot {
    public let device: DeviceState
    public let gateway: GatewayState

    public init(device: DeviceState, gateway: GatewayState) {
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

    public static func fromValue(v: JsonValue): DeviceSnapshot {
        let fields = JsonUtil.expectObject(v, "DeviceSnapshot")
        JsonUtil.rejectUnknown(fields, ["device", "gateway"], "DeviceSnapshot")
        return DeviceSnapshot(
            DeviceState.fromValue(JsonUtil.require(fields, "device", "DeviceSnapshot")),
            GatewayState.fromValue(JsonUtil.require(fields, "gateway", "DeviceSnapshot"))
        )
    }

    public static func fromJson(json: String): DeviceSnapshot {
        return DeviceSnapshot.fromValue(JsonUtil.parse(json))
    }
}

/// Agent 面向异构 Gateway 的统一快照。具体 Schema 仍由各 profile 严格解析，
/// 上层不能把环境节点强制解释为灯光节点，反之亦然。
public enum ProfileDeviceSnapshot {
    | Lighting(DeviceSnapshot)
    | Environment(EnvDeviceSnapshot)

    public func deviceId(): String {
        match (this) {
            case ProfileDeviceSnapshot.Lighting(snapshot) => snapshot.device.device_id
            case ProfileDeviceSnapshot.Environment(snapshot) => snapshot.device.device_id
        }
    }

    public func schemaVersion(): String {
        match (this) {
            case ProfileDeviceSnapshot.Lighting(_) => Contract.SCHEMA_VERSION
            case ProfileDeviceSnapshot.Environment(_) => "0.2-env-draft1"
        }
    }

    public func profile(): String {
        match (this) {
            case ProfileDeviceSnapshot.Lighting(_) => "lighting"
            case ProfileDeviceSnapshot.Environment(_) => "environment"
        }
    }

    public func availability(): Availability {
        match (this) {
            case ProfileDeviceSnapshot.Lighting(snapshot) => snapshot.gateway.availability
            case ProfileDeviceSnapshot.Environment(snapshot) => snapshot.gateway.availability
        }
    }

    public func toValue(): JsonValue {
        match (this) {
            case ProfileDeviceSnapshot.Lighting(snapshot) => snapshot.toValue()
            case ProfileDeviceSnapshot.Environment(snapshot) => snapshot.toValue()
        }
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ProfileDeviceSnapshot {
        let root = JsonUtil.expectObject(v, "ProfileDeviceSnapshot")
        let device = JsonUtil.expectObject(
            JsonUtil.require(root, "device", "ProfileDeviceSnapshot"),
            "ProfileDeviceSnapshot.device")
        let version = JsonUtil.expectString(
            JsonUtil.require(device, "schema_version", "ProfileDeviceSnapshot.device"),
            "schema_version")
        if (version == Contract.SCHEMA_VERSION) {
            return ProfileDeviceSnapshot.Lighting(DeviceSnapshot.fromValue(v))
        }
        if (version == "0.2-env-draft1") {
            return ProfileDeviceSnapshot.Environment(EnvDeviceSnapshot.fromValue(v))
        }
        throw ContractError("ProfileDeviceSnapshot: unsupported schema_version '${version}'")
    }

    public static func fromJson(json: String): ProfileDeviceSnapshot {
        return ProfileDeviceSnapshot.fromValue(JsonUtil.parse(json))
    }
}
