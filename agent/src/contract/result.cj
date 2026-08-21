// result.cj —— CommandResult 与 ToolExecutionResult（agent.contract 包）
//
// 对应契约第 12/13/16 节：
//   CommandResult  = set_light SUCCESS | set_control_mode SUCCESS | FAILED（含 DeviceError）
//   ToolExecutionResult = SUCCESS | FAILED（DeviceError 或 ToolError）| UNKNOWN（RESULT_TIMEOUT）
//
// 语义要点：
//   - SUCCESS 只代表「参数/模式检查通过、软件输出状态已设置」，不等于实体灯已被独立确认；
//   - 超时返回 UNKNOWN，不得臆断为 SUCCESS / FAILED（契约 13.1、14.2）。

package agent.contract

import agent.internal.*
import std.collection.*

/// Tool 层统一状态：SUCCESS / FAILED / UNKNOWN。
public enum ToolStatus <: ToString {
    | SUCCESS
    | FAILED
    | UNKNOWN

    public func toString(): String {
        match (this) {
            case ToolStatus.SUCCESS => "SUCCESS"
            case ToolStatus.FAILED => "FAILED"
            case ToolStatus.UNKNOWN => "UNKNOWN"
        }
    }

    public static func fromString(s: String): Option<ToolStatus> {
        match (s) {
            case "SUCCESS" => Some(ToolStatus.SUCCESS)
            case "FAILED" => Some(ToolStatus.FAILED)
            case "UNKNOWN" => Some(ToolStatus.UNKNOWN)
            case _ => None
        }
    }

    public operator func ==(right: ToolStatus): Bool {
        return this.toString() == right.toString()
    }
}

/// 设备侧错误：{ code: DeviceErrorCode, message }。
public struct DeviceError {
    public let code: DeviceErrorCode
    public let message: String

    public init(code: DeviceErrorCode, message: String) {
        this.code = code
        this.message = message
    }

    public func toValue(): JsonValue {
        return JObject([
            ("code", JString(code.toString())),
            ("message", JString(message))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): DeviceError {
        let fields = JsonUtil.expectObject(v, "DeviceError")
        JsonUtil.rejectUnknown(fields, ["code", "message"], "DeviceError")
        return DeviceError(
            EnumParser.deviceErrorCode(JsonUtil.require(fields, "code", "DeviceError"), "code"),
            JsonUtil.expectString(JsonUtil.require(fields, "message", "DeviceError"), "message")
        )
    }

    public static func fromJson(json: String): DeviceError {
        return DeviceError.fromValue(JsonUtil.parse(json))
    }
}

/// set_light 成功结果：reported.light 为执行后固件维护的灯 reported 状态。
public struct SetLightSuccessResult {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let request_id: String
    public let reported: LightReportedState

    public init(
        device_id: String,
        boot_id: String,
        seq: Int64,
        uptime_ms: Int64,
        request_id: String,
        reported: LightReportedState
    ) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.request_id = request_id
        this.reported = reported
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_COMMAND_RESULT)),
            ("device_id", JString(device_id)),
            ("boot_id", JString(boot_id)),
            ("seq", JInt(seq)),
            ("uptime_ms", JInt(uptime_ms)),
            ("request_id", JString(request_id)),
            ("command", JString("set_light")),
            ("status", JString("SUCCESS")),
            ("reported", JObject([
                ("light", reported.toValue())
            ]))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): SetLightSuccessResult {
        let fields = JsonUtil.expectObject(v, "SetLightSuccessResult")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms",
             "request_id", "command", "status", "reported"],
            "SetLightSuccessResult")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "SetLightSuccessResult")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_COMMAND_RESULT, "SetLightSuccessResult")
        JsonUtil.expectConstString(fields, "command", "set_light", "SetLightSuccessResult")
        JsonUtil.expectConstString(fields, "status", "SUCCESS", "SetLightSuccessResult")
        let reported = JsonUtil.expectObject(JsonUtil.require(fields, "reported", "SetLightSuccessResult"), "reported")
        JsonUtil.rejectUnknown(reported, ["light"], "SetLightSuccessResult.reported")
        return SetLightSuccessResult(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "SetLightSuccessResult"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "SetLightSuccessResult"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "SetLightSuccessResult"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "SetLightSuccessResult"),
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "SetLightSuccessResult"), "request_id"),
            LightReportedState.fromValue(JsonUtil.require(reported, "light", "SetLightSuccessResult.reported"))
        )
    }

    public static func fromJson(json: String): SetLightSuccessResult {
        return SetLightSuccessResult.fromValue(JsonUtil.parse(json))
    }
}

/// set_control_mode 成功结果：reported.control_mode 为切换后的控制模式。
public struct SetControlModeSuccessResult {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let request_id: String
    public let reported: ControlMode

    public init(
        device_id: String,
        boot_id: String,
        seq: Int64,
        uptime_ms: Int64,
        request_id: String,
        reported: ControlMode
    ) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.request_id = request_id
        this.reported = reported
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_COMMAND_RESULT)),
            ("device_id", JString(device_id)),
            ("boot_id", JString(boot_id)),
            ("seq", JInt(seq)),
            ("uptime_ms", JInt(uptime_ms)),
            ("request_id", JString(request_id)),
            ("command", JString("set_control_mode")),
            ("status", JString("SUCCESS")),
            ("reported", JObject([
                ("control_mode", JString(reported.toString()))
            ]))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): SetControlModeSuccessResult {
        let fields = JsonUtil.expectObject(v, "SetControlModeSuccessResult")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms",
             "request_id", "command", "status", "reported"],
            "SetControlModeSuccessResult")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "SetControlModeSuccessResult")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_COMMAND_RESULT, "SetControlModeSuccessResult")
        JsonUtil.expectConstString(fields, "command", "set_control_mode", "SetControlModeSuccessResult")
        JsonUtil.expectConstString(fields, "status", "SUCCESS", "SetControlModeSuccessResult")
        let reported = JsonUtil.expectObject(JsonUtil.require(fields, "reported", "SetControlModeSuccessResult"), "reported")
        JsonUtil.rejectUnknown(reported, ["control_mode"], "SetControlModeSuccessResult.reported")
        return SetControlModeSuccessResult(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "SetControlModeSuccessResult"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "SetControlModeSuccessResult"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "SetControlModeSuccessResult"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "SetControlModeSuccessResult"),
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "SetControlModeSuccessResult"), "request_id"),
            EnumParser.controlMode(JsonUtil.require(reported, "control_mode", "SetControlModeSuccessResult.reported"),
                "control_mode")
        )
    }

    public static func fromJson(json: String): SetControlModeSuccessResult {
        return SetControlModeSuccessResult.fromValue(JsonUtil.parse(json))
    }
}

/// FAILED 结果：command 为任意非空字符串（schema 未限定为枚举），error 为设备错误。
public struct FailedCommandResult {
    public let device_id: String
    public let boot_id: String
    public let seq: Int64
    public let uptime_ms: Int64
    public let request_id: String
    public let command: String
    public let error: DeviceError

    public init(
        device_id: String,
        boot_id: String,
        seq: Int64,
        uptime_ms: Int64,
        request_id: String,
        command: String,
        error: DeviceError
    ) {
        this.device_id = device_id
        this.boot_id = boot_id
        this.seq = seq
        this.uptime_ms = uptime_ms
        this.request_id = request_id
        this.command = command
        this.error = error
    }

    public func toValue(): JsonValue {
        return JObject([
            ("schema_version", JString(Contract.SCHEMA_VERSION)),
            ("type", JString(Contract.MESSAGE_TYPE_COMMAND_RESULT)),
            ("device_id", JString(device_id)),
            ("boot_id", JString(boot_id)),
            ("seq", JInt(seq)),
            ("uptime_ms", JInt(uptime_ms)),
            ("request_id", JString(request_id)),
            ("command", JString(command)),
            ("status", JString("FAILED")),
            ("error", error.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): FailedCommandResult {
        let fields = JsonUtil.expectObject(v, "FailedCommandResult")
        JsonUtil.rejectUnknown(fields,
            ["schema_version", "type", "device_id", "boot_id", "seq", "uptime_ms",
             "request_id", "command", "status", "error"],
            "FailedCommandResult")
        JsonUtil.expectConstString(fields, "schema_version", Contract.SCHEMA_VERSION, "FailedCommandResult")
        JsonUtil.expectConstString(fields, "type", Contract.MESSAGE_TYPE_COMMAND_RESULT, "FailedCommandResult")
        JsonUtil.expectConstString(fields, "status", "FAILED", "FailedCommandResult")
        return FailedCommandResult(
            JsonUtil.expectString(JsonUtil.require(fields, "device_id", "FailedCommandResult"), "device_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "boot_id", "FailedCommandResult"), "boot_id"),
            JsonUtil.expectNonNegInt(fields, "seq", "FailedCommandResult"),
            JsonUtil.expectNonNegInt(fields, "uptime_ms", "FailedCommandResult"),
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "FailedCommandResult"), "request_id"),
            JsonUtil.expectString(JsonUtil.require(fields, "command", "FailedCommandResult"), "command"),
            DeviceError.fromValue(JsonUtil.require(fields, "error", "FailedCommandResult"))
        )
    }

    public static func fromJson(json: String): FailedCommandResult {
        return FailedCommandResult.fromValue(JsonUtil.parse(json))
    }
}

/// CommandResult：set_light 成功 / set_control_mode 成功 / FAILED 之联合。
/// fromJson 先按 "status" 分发，SUCCESS 再按 "command" 区分具体命令。
public enum CommandResult {
    | SetLightSuccess(SetLightSuccessResult)
    | SetControlModeSuccess(SetControlModeSuccessResult)
    | Failed(FailedCommandResult)

    public func toValue(): JsonValue {
        match (this) {
            case CommandResult.SetLightSuccess(r) => r.toValue()
            case CommandResult.SetControlModeSuccess(r) => r.toValue()
            case CommandResult.Failed(r) => r.toValue()
        }
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): CommandResult {
        let fields = JsonUtil.expectObject(v, "CommandResult")
        let status = JsonUtil.expectString(JsonUtil.require(fields, "status", "CommandResult"), "status")
        match (status) {
            case "SUCCESS" =>
                let cmd = JsonUtil.expectString(JsonUtil.require(fields, "command", "CommandResult"), "command")
                match (cmd) {
                    case "set_light" => return CommandResult.SetLightSuccess(SetLightSuccessResult.fromValue(v))
                    case "set_control_mode" => return CommandResult.SetControlModeSuccess(
                        SetControlModeSuccessResult.fromValue(v))
                    case _ => throw ContractError(
                        "CommandResult: SUCCESS with unknown command '${cmd}' (expected set_light / set_control_mode)")
                }
            case "FAILED" => return CommandResult.Failed(FailedCommandResult.fromValue(v))
            case _ => throw ContractError("CommandResult: unknown status '${status}' (expected SUCCESS / FAILED)")
        }
    }

    public static func fromJson(json: String): CommandResult {
        return CommandResult.fromValue(JsonUtil.parse(json))
    }
}

// ---------------------------------------------------------------------------
// Tool 层结果（契约第 16 节）
// ---------------------------------------------------------------------------

/// Tool 成功 payload 的 reported 部分：light / control_mode 至少出现一个（minProperties=1）。
public struct ToolReportedPayload {
    public let light: Option<LightReportedState>
    public let control_mode: Option<ControlMode>

    public init(light: Option<LightReportedState>, control_mode: Option<ControlMode>) {
        this.light = light
        this.control_mode = control_mode
    }

    public func toValue(): JsonValue {
        var pairs = ArrayList<(String, JsonValue)>()
        match (light) {
            case Some(l) => pairs.add(("light", l.toValue()))
            case None => ()
        }
        match (control_mode) {
            case Some(m) => pairs.add(("control_mode", JString(m.toString())))
            case None => ()
        }
        return JObject(pairs.toArray())
    }

    public static func fromValue(v: JsonValue): ToolReportedPayload {
        let fields = JsonUtil.expectObject(v, "ToolReportedPayload")
        JsonUtil.rejectUnknown(fields, ["light", "control_mode"], "ToolReportedPayload")
        var light: Option<LightReportedState> = None
        var control_mode: Option<ControlMode> = None
        match (JsonUtil.optional(fields, "light")) {
            case Some(lv) => light = Some(LightReportedState.fromValue(lv))
            case None => ()
        }
        match (JsonUtil.optional(fields, "control_mode")) {
            case Some(mv) => control_mode = Some(EnumParser.controlMode(mv, "control_mode"))
            case None => ()
        }
        if (light.isNone() && control_mode.isNone()) {
            throw ContractError("ToolReportedPayload: at least one of light / control_mode is required")
        }
        return ToolReportedPayload(light, control_mode)
    }
}

/// Tool 成功 payload：{ "reported": ToolReportedPayload }。
public struct ToolSuccessPayload {
    public let reported: ToolReportedPayload

    public init(reported: ToolReportedPayload) {
        this.reported = reported
    }

    public func toValue(): JsonValue {
        return JObject([
            ("reported", reported.toValue())
        ])
    }

    public static func fromValue(v: JsonValue): ToolSuccessPayload {
        let fields = JsonUtil.expectObject(v, "ToolSuccessPayload")
        JsonUtil.rejectUnknown(fields, ["reported"], "ToolSuccessPayload")
        return ToolSuccessPayload(
            ToolReportedPayload.fromValue(JsonUtil.require(fields, "reported", "ToolSuccessPayload"))
        )
    }
}

/// Tool 成功结果：{ request_id, status:"SUCCESS", result }。
public struct ToolExecutionSuccess {
    public let request_id: String
    public let result: ToolSuccessPayload

    public init(request_id: String, result: ToolSuccessPayload) {
        this.request_id = request_id
        this.result = result
    }

    public func toValue(): JsonValue {
        return JObject([
            ("request_id", JString(request_id)),
            ("status", JString("SUCCESS")),
            ("result", result.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ToolExecutionSuccess {
        let fields = JsonUtil.expectObject(v, "ToolExecutionSuccess")
        JsonUtil.rejectUnknown(fields, ["request_id", "status", "result"], "ToolExecutionSuccess")
        JsonUtil.expectConstString(fields, "status", "SUCCESS", "ToolExecutionSuccess")
        return ToolExecutionSuccess(
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "ToolExecutionSuccess"), "request_id"),
            ToolSuccessPayload.fromValue(JsonUtil.require(fields, "result", "ToolExecutionSuccess"))
        )
    }

    public static func fromJson(json: String): ToolExecutionSuccess {
        return ToolExecutionSuccess.fromValue(JsonUtil.parse(json))
    }
}

/// Tool 侧错误码：STALE_STATE / DEVICE_OFFLINE / ROUTING_ERROR（契约未要求 Device 生成）。
public enum ToolErrorCode <: ToString {
    | STALE_STATE
    | DEVICE_OFFLINE
    | ROUTING_ERROR

    public func toString(): String {
        match (this) {
            case ToolErrorCode.STALE_STATE => "STALE_STATE"
            case ToolErrorCode.DEVICE_OFFLINE => "DEVICE_OFFLINE"
            case ToolErrorCode.ROUTING_ERROR => "ROUTING_ERROR"
        }
    }

    public static func fromString(s: String): Option<ToolErrorCode> {
        match (s) {
            case "STALE_STATE" => Some(ToolErrorCode.STALE_STATE)
            case "DEVICE_OFFLINE" => Some(ToolErrorCode.DEVICE_OFFLINE)
            case "ROUTING_ERROR" => Some(ToolErrorCode.ROUTING_ERROR)
            case _ => None
        }
    }

    public operator func ==(right: ToolErrorCode): Bool {
        return this.toString() == right.toString()
    }
}

/// Tool 层错误（非设备错误码）：{ code: ToolErrorCode, message }。
public struct ToolError {
    public let code: ToolErrorCode
    public let message: String

    public init(code: ToolErrorCode, message: String) {
        this.code = code
        this.message = message
    }

    public func toValue(): JsonValue {
        return JObject([
            ("code", JString(code.toString())),
            ("message", JString(message))
        ])
    }

    public static func fromValue(v: JsonValue): ToolError {
        let fields = JsonUtil.expectObject(v, "ToolError")
        JsonUtil.rejectUnknown(fields, ["code", "message"], "ToolError")
        let codeStr = JsonUtil.expectString(JsonUtil.require(fields, "code", "ToolError"), "code")
        match (ToolErrorCode.fromString(codeStr)) {
            case Some(c) =>
                return ToolError(c,
                    JsonUtil.expectString(JsonUtil.require(fields, "message", "ToolError"), "message"))
            case None => throw ContractError("ToolError: invalid code '${codeStr}'")
        }
    }
}

/// Tool 失败错误：设备错误（DeviceErrorCode）或 Tool 层错误（ToolErrorCode）。
public enum ToolFailedError {
    | Device(DeviceError)
    | Tool(ToolError)

    public func toValue(): JsonValue {
        match (this) {
            case ToolFailedError.Device(e) => e.toValue()
            case ToolFailedError.Tool(e) => e.toValue()
        }
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ToolFailedError {
        let fields = JsonUtil.expectObject(v, "ToolFailedError")
        let codeStr = JsonUtil.expectString(JsonUtil.require(fields, "code", "ToolFailedError"), "code")
        match (DeviceErrorCode.fromString(codeStr)) {
            case Some(_) => return ToolFailedError.Device(DeviceError.fromValue(v))
            case None =>
                match (ToolErrorCode.fromString(codeStr)) {
                    case Some(_) => return ToolFailedError.Tool(ToolError.fromValue(v))
                    case None => throw ContractError("ToolFailedError: invalid error code '${codeStr}'")
                }
        }
    }

    public static func fromJson(json: String): ToolFailedError {
        return ToolFailedError.fromValue(JsonUtil.parse(json))
    }
}

/// Tool 超时错误：code 固定为 RESULT_TIMEOUT（Tool 层状态，非 Device 错误码）。
public struct ToolTimeoutError {
    public let message: String

    public init(message: String) {
        this.message = message
    }

    public func toValue(): JsonValue {
        return JObject([
            ("code", JString("RESULT_TIMEOUT")),
            ("message", JString(message))
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ToolTimeoutError {
        let fields = JsonUtil.expectObject(v, "ToolTimeoutError")
        JsonUtil.rejectUnknown(fields, ["code", "message"], "ToolTimeoutError")
        JsonUtil.expectConstString(fields, "code", "RESULT_TIMEOUT", "ToolTimeoutError")
        return ToolTimeoutError(
            JsonUtil.expectString(JsonUtil.require(fields, "message", "ToolTimeoutError"), "message")
        )
    }

    public static func fromJson(json: String): ToolTimeoutError {
        return ToolTimeoutError.fromValue(JsonUtil.parse(json))
    }
}

/// Tool 失败结果：{ request_id, status:"FAILED", error }。
public struct ToolExecutionFailed {
    public let request_id: String
    public let error: ToolFailedError

    public init(request_id: String, error: ToolFailedError) {
        this.request_id = request_id
        this.error = error
    }

    public func toValue(): JsonValue {
        return JObject([
            ("request_id", JString(request_id)),
            ("status", JString("FAILED")),
            ("error", error.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ToolExecutionFailed {
        let fields = JsonUtil.expectObject(v, "ToolExecutionFailed")
        JsonUtil.rejectUnknown(fields, ["request_id", "status", "error"], "ToolExecutionFailed")
        JsonUtil.expectConstString(fields, "status", "FAILED", "ToolExecutionFailed")
        return ToolExecutionFailed(
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "ToolExecutionFailed"), "request_id"),
            ToolFailedError.fromValue(JsonUtil.require(fields, "error", "ToolExecutionFailed"))
        )
    }

    public static func fromJson(json: String): ToolExecutionFailed {
        return ToolExecutionFailed.fromValue(JsonUtil.parse(json))
    }
}

/// Tool 未知结果：{ request_id, status:"UNKNOWN", error: RESULT_TIMEOUT }。
/// 仅在超时（推荐 5s）且重试后仍无 command_result 时使用（契约 14.2 / 14.3）。
public struct ToolExecutionUnknown {
    public let request_id: String
    public let error: ToolTimeoutError

    public init(request_id: String, error: ToolTimeoutError) {
        this.request_id = request_id
        this.error = error
    }

    public func toValue(): JsonValue {
        return JObject([
            ("request_id", JString(request_id)),
            ("status", JString("UNKNOWN")),
            ("error", error.toValue())
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ToolExecutionUnknown {
        let fields = JsonUtil.expectObject(v, "ToolExecutionUnknown")
        JsonUtil.rejectUnknown(fields, ["request_id", "status", "error"], "ToolExecutionUnknown")
        JsonUtil.expectConstString(fields, "status", "UNKNOWN", "ToolExecutionUnknown")
        return ToolExecutionUnknown(
            JsonUtil.expectString(JsonUtil.require(fields, "request_id", "ToolExecutionUnknown"), "request_id"),
            ToolTimeoutError.fromValue(JsonUtil.require(fields, "error", "ToolExecutionUnknown"))
        )
    }

    public static func fromJson(json: String): ToolExecutionUnknown {
        return ToolExecutionUnknown.fromValue(JsonUtil.parse(json))
    }
}

/// ToolExecutionResult：SUCCESS / FAILED / UNKNOWN 之联合。fromJson 按 "status" 分发。
public enum ToolExecutionResult {
    | Success(ToolExecutionSuccess)
    | Failed(ToolExecutionFailed)
    | Unknown(ToolExecutionUnknown)

    public func toValue(): JsonValue {
        match (this) {
            case ToolExecutionResult.Success(r) => r.toValue()
            case ToolExecutionResult.Failed(r) => r.toValue()
            case ToolExecutionResult.Unknown(r) => r.toValue()
        }
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromValue(v: JsonValue): ToolExecutionResult {
        let fields = JsonUtil.expectObject(v, "ToolExecutionResult")
        let status = JsonUtil.expectString(JsonUtil.require(fields, "status", "ToolExecutionResult"), "status")
        match (status) {
            case "SUCCESS" => return ToolExecutionResult.Success(ToolExecutionSuccess.fromValue(v))
            case "FAILED" => return ToolExecutionResult.Failed(ToolExecutionFailed.fromValue(v))
            case "UNKNOWN" => return ToolExecutionResult.Unknown(ToolExecutionUnknown.fromValue(v))
            case _ => throw ContractError(
                "ToolExecutionResult: unknown status '${status}' (expected SUCCESS / FAILED / UNKNOWN)")
        }
    }

    public static func fromJson(json: String): ToolExecutionResult {
        return ToolExecutionResult.fromValue(JsonUtil.parse(json))
    }
}
