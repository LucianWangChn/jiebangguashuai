// common.cj —— Device Contract v0.1-rc1 基础枚举（agent.contract 包）
//
// 对应契约：
//   - Power        : "ON" | "OFF"                         （灯输出状态）
//   - ControlMode  : "AUTO" | "REMOTE"                    （控制模式）
//   - Availability : "ONLINE" | "STALE" | "OFFLINE"       （Gateway 计算的设备可用性）
//   - DeviceErrorCode: 错误码（CommandResult FAILED / Tool 失败共用）
//
// 每个枚举都提供：
//   - toString()         : 输出契约规定的 wire 字符串（严格限制，不产生枚举名之外的值）
//   - fromString(String) : 严格解析，非法值返回 None
//   - fromValue(JsonValue)：从 JSON 节点解析（带字段上下文错误信息）

package agent.contract

import agent.internal.*

/// 契约常量（schema_version 与消息 type 的固定取值）。
public class Contract {
    public static let SCHEMA_VERSION: String = "0.1-rc1"
    public static let MESSAGE_TYPE_STATE: String = "state"
    public static let MESSAGE_TYPE_EVENT: String = "event"
    public static let MESSAGE_TYPE_COMMAND: String = "command"
    public static let MESSAGE_TYPE_COMMAND_RESULT: String = "command_result"
}

/// 灯输出状态：ON / OFF。
/// 注意：reported.power 只代表固件软件层认为的输出状态，不代表实体灯已被独立确认。
public enum Power <: ToString {
    | ON
    | OFF

    public func toString(): String {
        match (this) {
            case Power.ON => "ON"
            case Power.OFF => "OFF"
        }
    }

    public static func fromString(s: String): Option<Power> {
        match (s) {
            case "ON" => Some(Power.ON)
            case "OFF" => Some(Power.OFF)
            case _ => None
        }
    }

    public operator func ==(right: Power): Bool {
        return this.toString() == right.toString()
    }
}

/// 控制模式：AUTO（WS63 本地规则）/ REMOTE（远端命令可执行）。
public enum ControlMode <: ToString {
    | AUTO
    | REMOTE

    public func toString(): String {
        match (this) {
            case ControlMode.AUTO => "AUTO"
            case ControlMode.REMOTE => "REMOTE"
        }
    }

    public static func fromString(s: String): Option<ControlMode> {
        match (s) {
            case "AUTO" => Some(ControlMode.AUTO)
            case "REMOTE" => Some(ControlMode.REMOTE)
            case _ => None
        }
    }

    public operator func ==(right: ControlMode): Bool {
        return this.toString() == right.toString()
    }
}

/// 设备可用性（由 Gateway 根据 last_state_age_ms 计算，设备本身不发送该字段）。
/// ONLINE: age <= 15000ms；STALE: age > 15000ms；OFFLINE: 明确检测到连接断开。
public enum Availability <: ToString {
    | ONLINE
    | STALE
    | OFFLINE

    public func toString(): String {
        match (this) {
            case Availability.ONLINE => "ONLINE"
            case Availability.STALE => "STALE"
            case Availability.OFFLINE => "OFFLINE"
        }
    }

    public static func fromString(s: String): Option<Availability> {
        match (s) {
            case "ONLINE" => Some(Availability.ONLINE)
            case "STALE" => Some(Availability.STALE)
            case "OFFLINE" => Some(Availability.OFFLINE)
            case _ => None
        }
    }

    public operator func ==(right: Availability): Bool {
        return this.toString() == right.toString()
    }
}

/// 设备侧错误码（Device Contract 第 13 节）。
public enum DeviceErrorCode <: ToString {
    | INVALID_ARGUMENT
    | UNKNOWN_DEVICE
    | MODE_CONFLICT
    | ACTUATOR_ERROR
    | UNSUPPORTED_COMMAND
    | REQUEST_ID_CONFLICT

    public func toString(): String {
        match (this) {
            case DeviceErrorCode.INVALID_ARGUMENT => "INVALID_ARGUMENT"
            case DeviceErrorCode.UNKNOWN_DEVICE => "UNKNOWN_DEVICE"
            case DeviceErrorCode.MODE_CONFLICT => "MODE_CONFLICT"
            case DeviceErrorCode.ACTUATOR_ERROR => "ACTUATOR_ERROR"
            case DeviceErrorCode.UNSUPPORTED_COMMAND => "UNSUPPORTED_COMMAND"
            case DeviceErrorCode.REQUEST_ID_CONFLICT => "REQUEST_ID_CONFLICT"
        }
    }

    public static func fromString(s: String): Option<DeviceErrorCode> {
        match (s) {
            case "INVALID_ARGUMENT" => Some(DeviceErrorCode.INVALID_ARGUMENT)
            case "UNKNOWN_DEVICE" => Some(DeviceErrorCode.UNKNOWN_DEVICE)
            case "MODE_CONFLICT" => Some(DeviceErrorCode.MODE_CONFLICT)
            case "ACTUATOR_ERROR" => Some(DeviceErrorCode.ACTUATOR_ERROR)
            case "UNSUPPORTED_COMMAND" => Some(DeviceErrorCode.UNSUPPORTED_COMMAND)
            case "REQUEST_ID_CONFLICT" => Some(DeviceErrorCode.REQUEST_ID_CONFLICT)
            case _ => None
        }
    }

    public operator func ==(right: DeviceErrorCode): Bool {
        return this.toString() == right.toString()
    }
}

/// 枚举解析辅助：把 JSON 字符串节点严格解析为枚举，非法值抛 ContractError。
public class EnumParser {
    public static func power(v: JsonValue, key: String): Power {
        let s = JsonUtil.expectString(v, key)
        match (Power.fromString(s)) {
            case Some(p) => return p
            case None => throw ContractError("field '${key}': invalid Power value '${s}' (allowed: ON, OFF)")
        }
    }

    public static func controlMode(v: JsonValue, key: String): ControlMode {
        let s = JsonUtil.expectString(v, key)
        match (ControlMode.fromString(s)) {
            case Some(m) => return m
            case None => throw ContractError("field '${key}': invalid ControlMode value '${s}' (allowed: AUTO, REMOTE)")
        }
    }

    public static func availability(v: JsonValue, key: String): Availability {
        let s = JsonUtil.expectString(v, key)
        match (Availability.fromString(s)) {
            case Some(a) => return a
            case None => throw ContractError(
                "field '${key}': invalid Availability value '${s}' (allowed: ONLINE, STALE, OFFLINE)")
        }
    }

    public static func deviceErrorCode(v: JsonValue, key: String): DeviceErrorCode {
        let s = JsonUtil.expectString(v, key)
        match (DeviceErrorCode.fromString(s)) {
            case Some(c) => return c
            case None => throw ContractError("field '${key}': invalid DeviceErrorCode value '${s}'")
        }
    }
}
