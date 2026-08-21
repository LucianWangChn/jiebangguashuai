// event.cj —— DeviceEvent 及子结构（agent.contract 包）
//
// 对应契约第 7 节：
//   事件名（RC1 仅此四种）：
//     motion_changed           PIR 触发变化            data: {from,to} Bool
//     brightness_changed       明暗变化                data: {from,to} Bool
//     light_reported_changed   灯 reported 状态变化    data: {from,to} Power（可带 caused_by）
//     control_mode_changed     控制模式变化            data: {from,to} ControlMode（可带 caused_by）
//
// caused_by 二选一：{"request_id": "..."} 或 {"source": "LOCAL_AUTO"}。

package agent.contract

import agent.internal.*
import std.collection.*

/// 事件触发来源：
///   Request(id)  —— 由某条命令（request_id）引起；
///   LocalAuto    —— 由设备本地 AUTO 规则引起（{"source":"LOCAL_AUTO"}）。
public enum CausedBy {
    | Request(String)
    | LocalAuto

    public func toValue(): JsonValue {
        match (this) {
            case CausedBy.Request(id) => JObject([("request_id", JString(id))])
            case CausedBy.LocalAuto => JObject([("source", JString("LOCAL_AUTO"))])
        }
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): CausedBy {
        let fields = JsonUtil.expectObject(v, "CausedBy")
        match (JsonUtil.objectGet(fields, "request_id")) {
            case Some(rv) =>
                JsonUtil.rejectUnknown(fields, ["request_id"], "CausedBy")
                return CausedBy.Request(JsonUtil.expectString(rv, "request_id"))
            case None =>
                JsonUtil.rejectUnknown(fields, ["source"], "CausedBy")
                let s = JsonUtil.expectString(JsonUtil.require(fields, "source", "CausedBy"), "source")
                if (s != "LOCAL_AUTO") {
                    throw ContractError("CausedBy: invalid source '${s}' (only LOCAL_AUTO)")
                }
                return CausedBy.LocalAuto
        }
    }

    public static func fromJson(json: String): CausedBy {
        return CausedBy.fromValue(JsonUtil.parse(json))
    }
}

/// 布尔变化对：data.from -> data.to（motion_changed / brightness_changed 共用）。
public struct BoolChange {
    public let from: Bool
    public let to: Bool

    public init(from: Bool, to: Bool) {
        this.from = from
        this.to = to
    }

    public func toValue(): JsonValue {
        return JObject([
            ("from", JBool(from)),
            ("to", JBool(to))
        ])
    }

    public static func fromValue(v: JsonValue): BoolChange {
        let fields = JsonUtil.expectObject(v, "BoolChange")
        JsonUtil.rejectUnknown(fields, ["from", "to"], "BoolChange")
        let from = JsonUtil.expectBool(JsonUtil.require(fields, "from", "BoolChange"), "from")
        let to = JsonUtil.expectBool(JsonUtil.require(fields, "to", "BoolChange"), "to")
        if (from == to) {
            throw ContractError("BoolChange: from and to must differ (schema oneOf)")
        }
        return BoolChange(from, to)
    }
}

/// 灯功率变化对（light_reported_changed 的 data）。
public struct PowerChange {
    public let from: Power
    public let to: Power

    public init(from: Power, to: Power) {
        this.from = from
        this.to = to
    }

    public func toValue(): JsonValue {
        return JObject([
            ("from", JString(from.toString())),
            ("to", JString(to.toString()))
        ])
    }

    public static func fromValue(v: JsonValue): PowerChange {
        let fields = JsonUtil.expectObject(v, "PowerChange")
        JsonUtil.rejectUnknown(fields, ["from", "to"], "PowerChange")
        let from = EnumParser.power(JsonUtil.require(fields, "from", "PowerChange"), "from")
        let to = EnumParser.power(JsonUtil.require(fields, "to", "PowerChange"), "to")
        if (from == to) {
            throw ContractError("PowerChange: from and to must differ (schema oneOf)")
        }
        return PowerChange(from, to)
    }
}

/// 控制模式变化对（control_mode_changed 的 data）。
public struct ControlModeChange {
    public let from: ControlMode
    public let to: ControlMode

    public init(from: ControlMode, to: ControlMode) {
        this.from = from
        this.to = to
    }

    public func toValue(): JsonValue {
        return JObject([
            ("from", JString(from.toString())),
            ("to", JString(to.toString()))
        ])
    }

    public static func fromValue(v: JsonValue): ControlModeChange {
        let fields = JsonUtil.expectObject(v, "ControlModeChange")
        JsonUtil.rejectUnknown(fields, ["from", "to"], "ControlModeChange")
        let from = EnumParser.controlMode(JsonUtil.require(fields, "from", "ControlModeChange"), "from")
        let to = EnumParser.controlMode(JsonUtil.require(fields, "to", "ControlModeChange"), "to")
        if (from == to) {
            throw ContractError("ControlModeChange: from and to must differ (schema oneOf)")
        }
        return ControlModeChange(from, to)
    }
}

/// motion_changed：PIR 触发状态变化事件。
public struct MotionChangedEvent {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let data: BoolChange

    public init(device_id: String, boot_id: String, seq: Int64, uptime_ms: Int64, data: BoolChange) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.data = data
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_EVENT)),
            ("device_id", JString(device_id)),
            ("boot_id", JString(boot_id)),
            ("seq", JInt(seq)),
            ("uptime_ms", JInt(uptime_ms)),
            ("name", JString("motion_changed")),
            ("data", data.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): MotionChangedEvent {
        let fields = JsonUtil.expectObject(v, "MotionChangedEvent")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms", "name", "data"],
            "MotionChangedEvent")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "MotionChangedEvent")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_EVENT, "MotionChangedEvent")
        JsonUtil.expectConstString(fields, "name", "motion_changed", "MotionChangedEvent")
        return MotionChangedEvent(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "MotionChangedEvent"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "MotionChangedEvent"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "MotionChangedEvent"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "MotionChangedEvent"),
            BoolChange.fromValue(JsonUtil.require(fields, "data", "MotionChangedEvent"))
        )
    }

    public static func fromJson(json: String): MotionChangedEvent {
        return MotionChangedEvent.fromValue(JsonUtil.parse(json))
    }
}

/// brightness_changed：明暗变化事件。
public struct BrightnessChangedEvent {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let data: BoolChange

    public init(device_id: String, boot_id: String, seq: Int64, uptime_ms: Int64, data: BoolChange) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.data = data
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_EVENT)),
            ("device_id", JString(device_id)),
            ("boot_id", JString(boot_id)),
            ("seq", JInt(seq)),
            ("uptime_ms", JInt(uptime_ms)),
            ("name", JString("brightness_changed")),
            ("data", data.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): BrightnessChangedEvent {
        let fields = JsonUtil.expectObject(v, "BrightnessChangedEvent")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms", "name", "data"],
            "BrightnessChangedEvent")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "BrightnessChangedEvent")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_EVENT, "BrightnessChangedEvent")
        JsonUtil.expectConstString(fields, "name", "brightness_changed", "BrightnessChangedEvent")
        return BrightnessChangedEvent(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "BrightnessChangedEvent"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "BrightnessChangedEvent"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "BrightnessChangedEvent"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "BrightnessChangedEvent"),
            BoolChange.fromValue(JsonUtil.require(fields, "data", "BrightnessChangedEvent"))
        )
    }

    public static func fromJson(json: String): BrightnessChangedEvent {
        return BrightnessChangedEvent.fromValue(JsonUtil.parse(json))
    }
}

/// light_reported_changed：灯 reported 状态变化事件（可带 caused_by）。
public struct LightReportedChangedEvent {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let caused_by: Option<CausedBy>
    public let data: PowerChange

    public init(
        device_id: String,
        boot_id: String,
        seq: Int64,
        uptime_ms: Int64,
        caused_by: Option<CausedBy>,
        data: PowerChange
    ) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.caused_by = caused_by
        this.data = data
    }

    public func toValue(): JsonValue {
        var pairs = ArrayList<(String, JsonValue)>()
        pairs.add(("schema_version", JString(Contract.SCHEMA_VERSION)))
        pairs.add(("type", JString(Contract.MESSAGE_TYPE_EVENT)))
        pairs.add(("device_id", JString(device_id)))
        pairs.add(("boot_id", JString(boot_id)))
        pairs.add(("seq", JInt(seq)))
        pairs.add(("uptime_ms", JInt(uptime_ms)))
        pairs.add(("name", JString("light_reported_changed")))
        match (caused_by) {
            case Some(cb) => pairs.add(("caused_by", cb.toValue()))
            case None => ()
        }
        pairs.add(("data", data.toValue()))
        return JObject(pairs.toArray())
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): LightReportedChangedEvent {
        let fields = JsonUtil.expectObject(v, "LightReportedChangedEvent")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms", "name", "caused_by", "data"],
            "LightReportedChangedEvent")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "LightReportedChangedEvent")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_EVENT, "LightReportedChangedEvent")
        JsonUtil.expectConstString(fields, "name", "light_reported_changed", "LightReportedChangedEvent")
        var caused_by: Option<CausedBy> = None
        match (JsonUtil.optional(fields, "caused_by")) {
            case Some(cv) => caused_by = Some(CausedBy.fromValue(cv))
            case None => ()
        }
        return LightReportedChangedEvent(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "LightReportedChangedEvent"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "LightReportedChangedEvent"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "LightReportedChangedEvent"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "LightReportedChangedEvent"),
            caused_by,
            PowerChange.fromValue(JsonUtil.require(fields, "data", "LightReportedChangedEvent"))
        )
    }

    public static func fromJson(json: String): LightReportedChangedEvent {
        return LightReportedChangedEvent.fromValue(JsonUtil.parse(json))
    }
}

/// control_mode_changed：控制模式变化事件（可带 caused_by）。
public struct ControlModeChangedEvent {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let caused_by: Option<CausedBy>
    public let data: ControlModeChange

    public init(
        device_id: String,
        boot_id: String,
        seq: Int64,
        uptime_ms: Int64,
        caused_by: Option<CausedBy>,
        data: ControlModeChange
    ) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.caused_by = caused_by
        this.data = data
    }

    public func toValue(): JsonValue {
        var pairs = ArrayList<(String, JsonValue)>()
        pairs.add(("schema_version", JString(Contract.SCHEMA_VERSION)))
        pairs.add(("type", JString(Contract.MESSAGE_TYPE_EVENT)))
        pairs.add(("device_id", JString(device_id)))
        pairs.add(("boot_id", JString(boot_id)))
        pairs.add(("seq", JInt(seq)))
        pairs.add(("uptime_ms", JInt(uptime_ms)))
        pairs.add(("name", JString("control_mode_changed")))
        match (caused_by) {
            case Some(cb) => pairs.add(("caused_by", cb.toValue()))
            case None => ()
        }
        pairs.add(("data", data.toValue()))
        return JObject(pairs.toArray())
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ControlModeChangedEvent {
        let fields = JsonUtil.expectObject(v, "ControlModeChangedEvent")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms", "name", "caused_by", "data"],
            "ControlModeChangedEvent")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "ControlModeChangedEvent")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_EVENT, "ControlModeChangedEvent")
        JsonUtil.expectConstString(fields, "name", "control_mode_changed", "ControlModeChangedEvent")
        var caused_by: Option<CausedBy> = None
        match (JsonUtil.optional(fields, "caused_by")) {
            case Some(cv) => caused_by = Some(CausedBy.fromValue(cv))
            case None => ()
        }
        return ControlModeChangedEvent(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "ControlModeChangedEvent"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "ControlModeChangedEvent"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "ControlModeChangedEvent"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "ControlModeChangedEvent"),
            caused_by,
            ControlModeChange.fromValue(JsonUtil.require(fields, "data", "ControlModeChangedEvent"))
        )
    }

    public static func fromJson(json: String): ControlModeChangedEvent {
        return ControlModeChangedEvent.fromValue(JsonUtil.parse(json))
    }
}

/// DeviceEvent：四种事件之联合。fromJson 依据 "name" 字段分发到具体事件类型。
public enum DeviceEvent {
    | MotionChanged(MotionChangedEvent)
    | BrightnessChanged(BrightnessChangedEvent)
    | LightReportedChanged(LightReportedChangedEvent)
    | ControlModeChanged(ControlModeChangedEvent)

    /// 事件名（契约第 7.5 节）。
    public func name(): String {
        match (this) {
            case DeviceEvent.MotionChanged(_) => "motion_changed"
            case DeviceEvent.BrightnessChanged(_) => "brightness_changed"
            case DeviceEvent.LightReportedChanged(_) => "light_reported_changed"
            case DeviceEvent.ControlModeChanged(_) => "control_mode_changed"
        }
    }

    public func toValue(): JsonValue {
        match (this) {
            case DeviceEvent.MotionChanged(e) => e.toValue()
            case DeviceEvent.BrightnessChanged(e) => e.toValue()
            case DeviceEvent.LightReportedChanged(e) => e.toValue()
            case DeviceEvent.ControlModeChanged(e) => e.toValue()
        }
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): DeviceEvent {
        let fields = JsonUtil.expectObject(v, "DeviceEvent")
        let name = JsonUtil.expectString(JsonUtil.require(fields, "name", "DeviceEvent"), "name")
        match (name) {
            case "motion_changed" => return DeviceEvent.MotionChanged(MotionChangedEvent.fromValue(v))
            case "brightness_changed" => return DeviceEvent.BrightnessChanged(BrightnessChangedEvent.fromValue(v))
            case "light_reported_changed" => return DeviceEvent.LightReportedChanged(LightReportedChangedEvent.fromValue(v))
            case "control_mode_changed" => return DeviceEvent.ControlModeChanged(ControlModeChangedEvent.fromValue(v))
            case _ => throw ContractError("DeviceEvent: unknown event name '${name}'")
        }
    }

    public static func fromJson(json: String): DeviceEvent {
        return DeviceEvent.fromValue(JsonUtil.parse(json))
    }
}
