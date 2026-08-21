// command.cj —— Command（agent.contract 包）
//
// 对应契约第 9/10/11 节：
//   set_light          : args.power ∈ {ON, OFF}；仅 REMOTE 模式可执行，AUTO 返回 MODE_CONFLICT
//   set_control_mode   : args.mode ∈ {AUTO, REMOTE}
//
// 公共字段：schema_version / type="command" / request_id（系统级幂等键）/ device_id / command / args。

package agent.contract

import agent.internal.*

/// set_light 命令：请求把灯输出状态设为 power。
public struct SetLightCommand {
    public let request_id: String
    public let device_id: String
    public let power: Power

    public init(request_id: String, device_id: String, power: Power) {
        this.request_id = request_id
        this.device_id = device_id
        this.power = power
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_COMMAND)),
            ("request_id", JString(request_id)),
            ("device_id", JString(device_id)),
            ("command", JString("set_light")),
            ("args", JObject([
                ("power", JString(power.toString()))
            ]))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): SetLightCommand {
        let fields = JsonUtil.expectObject(v, "SetLightCommand")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "request_id", "device_id", "command", "args"],
            "SetLightCommand")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "SetLightCommand")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_COMMAND, "SetLightCommand")
        JsonUtil.expectConstString(fields, "command", "set_light", "SetLightCommand")
        let args = JsonUtil.expectObject(JsonUtil.require(fields, "args", "SetLightCommand"), "args")
        JsonUtil.rejectUnknown(args, ["power"], "SetLightCommand.args")
        return SetLightCommand(
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "SetLightCommand"), "request_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "SetLightCommand"), "device_id"),
            EnumParser.power(JsonUtil.require(args, "power", "SetLightCommand.args"), "power")
        )
    }

    public static func fromJson(json: String): SetLightCommand {
        return SetLightCommand.fromValue(JsonUtil.parse(json))
    }
}

/// set_control_mode 命令：把控制模式切到 mode。
public struct SetControlModeCommand {
    public let request_id: String
    public let device_id: String
    public let mode: ControlMode

    public init(request_id: String, device_id: String, mode: ControlMode) {
        this.request_id = request_id
        this.device_id = device_id
        this.mode = mode
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_COMMAND)),
            ("request_id", JString(request_id)),
            ("device_id", JString(device_id)),
            ("command", JString("set_control_mode")),
            ("args", JObject([
                ("mode", JString(mode.toString()))
            ]))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): SetControlModeCommand {
        let fields = JsonUtil.expectObject(v, "SetControlModeCommand")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "request_id", "device_id", "command", "args"],
            "SetControlModeCommand")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "SetControlModeCommand")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_COMMAND, "SetControlModeCommand")
        JsonUtil.expectConstString(fields, "command", "set_control_mode", "SetControlModeCommand")
        let args = JsonUtil.expectObject(JsonUtil.require(fields, "args", "SetControlModeCommand"), "args")
        JsonUtil.rejectUnknown(args, ["mode"], "SetControlModeCommand.args")
        return SetControlModeCommand(
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "SetControlModeCommand"), "request_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "SetControlModeCommand"), "device_id"),
            EnumParser.controlMode(JsonUtil.require(args, "mode", "SetControlModeCommand.args"), "mode")
        )
    }

    public static func fromJson(json: String): SetControlModeCommand {
        return SetControlModeCommand.fromValue(JsonUtil.parse(json))
    }
}

/// Command：两种命令之联合。fromJson 依据 "command" 字段分发。
public enum Command {
    | SetLight(SetLightCommand)
    | SetControlMode(SetControlModeCommand)

    /// 命令名。
    public func name(): String {
        match (this) {
            case Command.SetLight(_) => "set_light"
            case Command.SetControlMode(_) => "set_control_mode"
        }
    }

    public func toValue(): JsonValue {
        match (this) {
            case Command.SetLight(c) => c.toValue()
            case Command.SetControlMode(c) => c.toValue()
        }
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): Command {
        let fields = JsonUtil.expectObject(v, "Command")
        let cmd = JsonUtil.expectString(JsonUtil.require(fields, "command", "Command"), "command")
        match (cmd) {
            case "set_light" => return Command.SetLight(SetLightCommand.fromValue(v))
            case "set_control_mode" => return Command.SetControlMode(SetControlModeCommand.fromValue(v))
            case _ => throw ContractError("Command: unknown command '${cmd}'")
        }
    }

    public static func fromJson(json: String): Command {
        return Command.fromValue(JsonUtil.parse(json))
    }
}
