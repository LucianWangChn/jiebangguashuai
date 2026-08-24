// service_contract.cj —— OpenHarmony ↔ Product Agent HTTP 数据契约。

package agent.service

import agent.internal.*

public class AgentRequest {
    public let request_id: String
    public let device_id: String
    public let principal: String
    public let text: String

    public init(request_id: String, device_id: String, principal: String, text: String) {
        this.request_id = request_id
        this.device_id = device_id
        this.principal = principal
        this.text = text
    }

    public func toValue(): JsonValue {
        return JObject([
            ("request_id", JString(request_id)),
            ("device_id", JString(device_id)),
            ("principal", JString(principal)),
            ("text", JString(text))
        ])
    }

    public func fingerprint(): String {
        return JsonUtil.stringify(toValue())
    }

    public static func fromJson(json: String): AgentRequest {
        let fields = JsonUtil.expectObject(JsonUtil.parse(json), "AgentRequest")
        JsonUtil.rejectUnknown(fields,
            ["request_id", "device_id", "principal", "text"], "AgentRequest")
        let requestId = requiredText(fields, "request_id", 128, "AgentRequest")
        let deviceId = requiredText(fields, "device_id", 128, "AgentRequest")
        let principal = requiredText(fields, "principal", 128, "AgentRequest")
        let text = requiredText(fields, "text", 2000, "AgentRequest")
        return AgentRequest(requestId, deviceId, principal, text)
    }

    private static func requiredText(
        fields: Array<(String, JsonValue)>, key: String, maxSize: Int64, context: String
    ): String {
        let value = JsonUtil.expectString(JsonUtil.require(fields, key, context), key)
        let trimmed = value.trimAscii()
        if (trimmed.isEmpty() || trimmed.size > maxSize) {
            throw ContractError("${context}: field '${key}' must be 1..${maxSize} characters")
        }
        return trimmed
    }
}

public class AuthorizationDecision {
    public let request_id: String
    public let approved: Bool
    public let principal: String

    public init(request_id: String, approved: Bool, principal: String) {
        this.request_id = request_id
        this.approved = approved
        this.principal = principal
    }

    public func sameAs(other: AuthorizationDecision): Bool {
        return request_id == other.request_id && approved == other.approved && principal == other.principal
    }

    public static func fromJson(json: String): AuthorizationDecision {
        let fields = JsonUtil.expectObject(JsonUtil.parse(json), "AuthorizationDecision")
        JsonUtil.rejectUnknown(fields,
            ["request_id", "approved", "principal"], "AuthorizationDecision")
        let requestId = requiredText(fields, "request_id", 128)
        let principal = requiredText(fields, "principal", 128)
        let approved = JsonUtil.expectBool(
            JsonUtil.require(fields, "approved", "AuthorizationDecision"), "approved")
        return AuthorizationDecision(requestId, approved, principal)
    }

    private static func requiredText(
        fields: Array<(String, JsonValue)>, key: String, maxSize: Int64
    ): String {
        let value = JsonUtil.expectString(
            JsonUtil.require(fields, key, "AuthorizationDecision"), key).trimAscii()
        if (value.isEmpty() || value.size > maxSize) {
            throw ContractError(
                "AuthorizationDecision: field '${key}' must be 1..${maxSize} characters")
        }
        return value
    }
}

public class TaskStatus {
    public static let PENDING_AUTHORIZATION: String = "PENDING_AUTHORIZATION"
    public static let RUNNING: String = "RUNNING"
    public static let SUCCESS: String = "SUCCESS"
    public static let FAILED: String = "FAILED"
    public static let UNKNOWN: String = "UNKNOWN"
    public static let NEEDS_INPUT: String = "NEEDS_INPUT"
    public static let DENIED: String = "DENIED"
}

public class TaskRecord {
    public let request_id: String
    public let device_id: String
    public var status: String
    public var detail: String
    public var outcome: Option<String>
    /// Product Agent 快照 envelope 的 JSON；None 时对外输出 null。
    public var snapshot_json: Option<String>

    public init(
        request_id: String,
        device_id: String,
        status: String,
        detail: String,
        outcome: Option<String>,
        snapshot_json: Option<String>
    ) {
        this.request_id = request_id
        this.device_id = device_id
        this.status = status
        this.detail = detail
        this.outcome = outcome
        this.snapshot_json = snapshot_json
    }

    public func copy(): TaskRecord {
        return TaskRecord(request_id, device_id, status, detail, outcome, snapshot_json)
    }

    public func toValue(): JsonValue {
        let outcomeValue = match (outcome) {
            case Some(value) => JString(value)
            case None => JNull
        }
        let snapshotValue = match (snapshot_json) {
            case Some(value) => JsonUtil.parse(value)
            case None => JNull
        }
        return JObject([
            ("request_id", JString(request_id)),
            ("device_id", JString(device_id)),
            ("status", JString(status)),
            ("detail", JString(detail)),
            ("outcome", outcomeValue),
            ("snapshot", snapshotValue)
        ])
    }

    public func toJson(): String {
        return JsonUtil.stringify(toValue())
    }
}

public struct ServiceResponse {
    public let status: UInt16
    public let body: String

    public init(status: UInt16, body: String) {
        this.status = status
        this.body = body
    }
}

public class ServiceJson {
    public static func error(status: UInt16, code: String, message: String): ServiceResponse {
        return ServiceResponse(status, JsonUtil.stringify(JObject([
            ("ok", JBool(false)),
            ("code", JString(code)),
            ("message", JString(message))
        ])))
    }

    public static func task(status: UInt16, record: TaskRecord): ServiceResponse {
        return ServiceResponse(status, record.toJson())
    }
}
