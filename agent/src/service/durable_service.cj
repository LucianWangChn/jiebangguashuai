// Persistent service orchestration. Gateway stores records; Cangjie owns decisions.
package agent.service

import agent.adapter.*
import agent.internal.*
import agent.planner.*
import std.collection.*
import std.convert.*
import std.random.*
import std.sync.*
import std.time.*

public class ServiceFields {
    public static func object(value: JsonValue): Array<(String, JsonValue)> {
        let fields = JsonUtil.expectObject(value, "service")
        let seen = HashSet<String>()
        for ((key, _) in fields) {
            if (seen.contains(key)) { throw ContractError("duplicate field") }
            seen.add(key)
        }
        return fields
    }
    public static func value(f: Array<(String, JsonValue)>, k: String): JsonValue {
        return JsonUtil.require(f, k, "service")
    }
    public static func optional(f: Array<(String, JsonValue)>, k: String): JsonValue {
        for ((key,v) in f) { if (key == k) { return v } }
        return JNull
    }
    public static func text(f: Array<(String, JsonValue)>, k: String): String {
        return JsonUtil.expectString(value(f,k), k)
    }
    public static func number(f: Array<(String, JsonValue)>, k: String): Int64 {
        return JsonUtil.expectInt(value(f,k), k)
    }
    public static func array(v: JsonValue): Array<JsonValue> {
        match (v) { case JArray(items) => return items
            case _ => throw ContractError("array required") }
    }
    public static func set(f: Array<(String, JsonValue)>, k: String, v: JsonValue): Array<(String, JsonValue)> {
        let result = ArrayList<(String,JsonValue)>()
        var found = false
        for ((key,old) in f) {
            result.add((key, if (key == k) { v } else { old }))
            if (key == k) { found = true }
        }
        if (!found) { result.add((k,v)) }
        return result.toArray()
    }
    public static func identifier(v: String, limit: Int64): String {
        if (v.isEmpty() || v.size > limit) { throw ContractError("invalid identifier length") }
        let first = v.toArray()[0]
        if (!((first >= 65 && first <= 90) || (first >= 97 && first <= 122) ||
            (first >= 48 && first <= 57))) { throw ContractError("identifier must start with a letter or digit") }
        for (b in v.toArray()) {
            if (!((b >= 65 && b <= 90) || (b >= 97 && b <= 122) ||
                (b >= 48 && b <= 57) || b == 95 || b == 45)) {
                throw ContractError("identifier must contain ASCII letters digits underscore or hyphen")
            }
        }
        return v
    }
    public static func now(): Int64 { return DateTime.nowUTC().toUnixTimeStamp().toSeconds() }
}

public class ServiceStoreFailure <: Exception {
    public let status: UInt16
    public init(status: UInt16) { super("service persistence unavailable or conflicting"); this.status = status }
}

public class DurableServiceRepository {
    private let transport: GatewayTransport
    public init(transport: GatewayTransport) { this.transport = transport }
    public func get(id: String, principal: String): Option<JsonValue> {
        let response = request("GET",
            "/v1/service-records?service_id=${id}&principal=${principal}", None)
        if (response.status == 404) { return None }
        if (response.status != 200) { throw ServiceStoreFailure(UInt16(response.status)) }
        return Some(validate(response.body,id,principal))
    }
    public func put(id: String, principal: String, version: Int64, snapshot: JsonValue,
        actions!: Array<JsonValue> = []): JsonValue {
        let body = JsonUtil.stringify(JObject([
            ("service_id",JString(id)),("principal",JString(principal)),
            ("expected_version",JInt(version)),("snapshot",snapshot),
            ("events",JArray([JObject([("event_id",JString("revision-${version + 1}"))])])),
            ("actions",JArray(actions))]))
        let response = request("POST","/v1/service-records",Some(body))
        if (response.status != 200 && response.status != 201) {
            throw ServiceStoreFailure(UInt16(response.status))
        }
        let saved = validate(response.body,id,principal)
        if (ServiceFields.number(ServiceFields.object(saved),"version") != version + 1) {
            throw ServiceStoreFailure(503)
        }
        return saved
    }
    private func request(method: String, path: String, body: Option<String>): GatewayHttpResponse {
        try { return transport.request(method,path,body,"application/json")
        } catch (_: Exception) { throw ServiceStoreFailure(503) }
    }
    private func validate(body: String, id: String, principal: String): JsonValue {
        try {
            let record = JsonUtil.parse(body)
            let f = ServiceFields.object(record)
            let sf = ServiceFields.object(ServiceFields.value(f,"snapshot"))
            if (ServiceFields.text(f,"service_id") != id || ServiceFields.text(f,"principal") != principal ||
                ServiceFields.text(sf,"service_id") != id || ServiceFields.text(sf,"principal") != principal ||
                ServiceFields.number(f,"version") < 1) { throw ContractError("persistence identity mismatch") }
            if (ServiceFields.number(sf,"plan_revision") != 1 ||
                ServiceFields.text(sf,"nonce").isEmpty() ||
                ServiceFields.text(sf,"create_fingerprint").isEmpty()) { throw ContractError("invalid stored plan") }
            let state = ServiceFields.text(sf,"status")
            if (!(state == "PENDING_CONFIRMATION" || state == "CONFIRMED" || state == "RUNNING" ||
                state == "SUCCESS" || state == "FAILED" || state == "PARTIAL" ||
                state == "UNKNOWN" || state == "EXPIRED" || state == "DENIED")) {
                throw ContractError("invalid stored status")
            }
            let _ = ServiceFields.number(sf,"confirmation_expires_at")
            let _ = ServiceFields.number(sf,"execute_after")
            let _ = ServiceFields.number(sf,"execute_before")
            let steps = ServiceFields.array(ServiceFields.value(sf,"steps"))
            if (steps.size < 1 || steps.size > 8) { throw ContractError("invalid stored steps") }
            for (step in steps) {
                let fields = ServiceFields.object(step)
                let _ = ServiceFields.identifier(ServiceFields.text(fields,"step_id"),40)
                let _ = ServiceFields.identifier(ServiceFields.text(fields,"device_id"),128)
                let _ = ServiceFields.text(fields,"text")
                let _ = ServiceFields.text(fields,"status")
                let _ = ServiceFields.value(fields,"result")
            }
            let history = ServiceFields.array(ServiceFields.value(sf,"history"))
            if (history.size > 32) { throw ContractError("invalid stored action history") }
            for (item in history) {
                let fields = ServiceFields.object(item)
                let _ = ServiceFields.identifier(ServiceFields.text(fields,"action_id"),64)
                let _ = ServiceFields.text(fields,"fingerprint")
            }
            match (ServiceFields.value(sf,"last_action_id")) {
                case JNull => ()
                case JString(v) => let _ = ServiceFields.identifier(v,64)
                case _ => throw ContractError("invalid stored action receipt")
            }
            return record
        } catch (_: Exception) { throw ServiceStoreFailure(503) }
    }
}

public class DurableServiceApplication {
    private let repository: DurableServiceRepository
    private let application: ProductAgentApplication
    private let mutex = Mutex()
    public init(repository: DurableServiceRepository, application: ProductAgentApplication) {
        this.repository = repository
        this.application = application
    }

    public func create(json: String, principal: String): ServiceResponse {
        mutex.lock()
        try {
            let f = ServiceFields.object(JsonUtil.parse(json))
            JsonUtil.rejectUnknown(f,["service_id","principal","steps","confirmation_ttl_seconds",
                "execute_after","execute_before"],"ServiceCreate")
            if (ServiceFields.text(f,"principal") != principal) { return mismatch() }
            let id = ServiceFields.identifier(ServiceFields.text(f,"service_id"),40)
            let source = ServiceFields.array(ServiceFields.value(f,"steps"))
            if (source.size < 1 || source.size > 8) { throw ContractError("1..8 steps required") }
            let steps = ArrayList<JsonValue>()
            let ids = HashSet<String>()
            for (step in source) {
                let sf = ServiceFields.object(step)
                JsonUtil.rejectUnknown(sf,["step_id","device_id","text"],"ServiceStep")
                let sid = ServiceFields.identifier(ServiceFields.text(sf,"step_id"),40)
                if (ids.contains(sid)) { throw ContractError("step IDs must be unique") }
                ids.add(sid)
                let device = ServiceFields.identifier(ServiceFields.text(sf,"device_id"),128)
                let text = ServiceFields.text(sf,"text")
                if (text.size > 2000 || ExplicitCommandParser.hasNegation(text)) {
                    throw ContractError("invalid step text")
                }
                match (ExplicitCommandParser.parse(text)) {
                    case None => throw ContractError("step capability is not registered")
                    case Some(_) => ()
                }
                steps.add(JObject([("step_id",JString(sid)),("device_id",JString(device)),
                    ("text",JString(text)),("status",JString("PENDING")),("result",JNull)]))
            }
            let fingerprint = JsonUtil.stringify(JObject([
                ("steps",JArray(steps.toArray())),
                ("confirmation_ttl_seconds",ServiceFields.optional(f,"confirmation_ttl_seconds")),
                ("execute_after",ServiceFields.optional(f,"execute_after")),
                ("execute_before",ServiceFields.optional(f,"execute_before"))]))
            match (repository.get(id,principal)) {
                case Some(stored) =>
                    let snapshot = ServiceFields.object(ServiceFields.value(ServiceFields.object(stored),"snapshot"))
                    if (ServiceFields.text(snapshot,"create_fingerprint") != fingerprint) {
                        return ServiceJson.error(409,"SERVICE_ID_CONFLICT","service content differs")
                    }
                    return view(recover(stored,principal))
                case None => ()
            }
            let now = ServiceFields.now()
            let ttl = optionNumber(f,"confirmation_ttl_seconds",300)
            let after = optionNumber(f,"execute_after",now)
            let before = optionNumber(f,"execute_before",now + 3600)
            if (ttl < 1 || ttl > 86400 || after < 0 || before <= after || before <= now ||
                before - now > 2592000) { throw ContractError("invalid confirmation or execution window") }
            let nonce = RequestIds().next("confirm")
            let snapshot = JObject([("service_id",JString(id)),("principal",JString(principal)),
                ("plan_revision",JInt(1)),("status",JString("PENDING_CONFIRMATION")),
                ("nonce",JString(nonce)),("confirmation_expires_at",JInt(now+ttl)),
                ("execute_after",JInt(after)),("execute_before",JInt(before)),
                ("steps",JArray(steps.toArray())),("history",JArray([])),
                ("last_action_id",JNull),("create_fingerprint",JString(fingerprint))])
            return view(repository.put(id,principal,0,snapshot),status: 201)
        } catch (e: ServiceStoreFailure) {
            return storeError(e)
        } catch (_: Exception) {
            return ServiceJson.error(400,"INVALID_SERVICE","invalid service fields or persistence response")
        } finally { mutex.unlock() }
    }

    public func get(id: String, principal: String): ServiceResponse {
        mutex.lock()
        try {
            ServiceFields.identifier(id,40)
            match (repository.get(id,principal)) {
                case None => return ServiceJson.error(404,"SERVICE_NOT_FOUND","service is unknown")
                case Some(record) => return view(recover(record,principal))
            }
        } catch (e: ServiceStoreFailure) { return storeError(e)
        } catch (_: Exception) { return ServiceJson.error(503,"SERVICE_UNAVAILABLE","unable to read service")
        } finally { mutex.unlock() }
    }

    public func action(json: String, principal: String, clientId!: String = "internal"): ServiceResponse {
        mutex.lock()
        try {
            let f = ServiceFields.object(JsonUtil.parse(json))
            JsonUtil.rejectUnknown(f,["service_id","principal","action_id","plan_revision","nonce","action"],"ServiceAction")
            if (ServiceFields.text(f,"principal") != principal) { return mismatch() }
            let id = ServiceFields.identifier(ServiceFields.text(f,"service_id"),40)
            let aid = ServiceFields.identifier(ServiceFields.text(f,"action_id"),64)
            let name = ServiceFields.text(f,"action")
            let revision = ServiceFields.number(f,"plan_revision")
            let nonce = ServiceFields.text(f,"nonce")
            if (nonce.isEmpty() || nonce.size > 256) { throw ContractError("invalid nonce length") }
            let fingerprint = JsonUtil.stringify(JObject([("action",JString(name)),
                ("plan_revision",JInt(revision)),("nonce",JString(nonce))]))
            var record = match (repository.get(id,principal)) {
                case Some(v) => recover(v,principal)
                case None => return ServiceJson.error(404,"SERVICE_NOT_FOUND","service is unknown")
            }
            var wrapper = ServiceFields.object(record)
            var snapshot = ServiceFields.object(ServiceFields.value(wrapper,"snapshot"))
            let history = ArrayList<JsonValue>()
            for (item in ServiceFields.array(ServiceFields.value(snapshot,"history"))) {
                let hf = ServiceFields.object(item)
                if (ServiceFields.text(hf,"action_id") == aid) {
                    if (ServiceFields.text(hf,"fingerprint") != fingerprint) {
                        return ServiceJson.error(409,"ACTION_ID_CONFLICT","action content differs")
                    }
                    return view(record)
                }
                history.add(item)
            }
            if (history.size >= 32) { return ServiceJson.error(409,"ACTION_LIMIT","service action limit reached") }
            if (revision != ServiceFields.number(snapshot,"plan_revision") || nonce != ServiceFields.text(snapshot,"nonce")) {
                return ServiceJson.error(409,"STALE_CONFIRMATION","confirmation does not match the plan")
            }
            let now = ServiceFields.now()
            let state = ServiceFields.text(snapshot,"status")
            var run = false
            if (name == "APPROVE" || name == "DENY") {
                if (state != "PENDING_CONFIRMATION") { return invalidState() }
                if (now >= ServiceFields.number(snapshot,"confirmation_expires_at")) {
                    return ServiceJson.error(409,"CONFIRMATION_EXPIRED","confirmation ticket expired")
                }
                if (name == "DENY") { snapshot = ServiceFields.set(snapshot,"status",JString("DENIED"))
                } else {
                    if (now >= ServiceFields.number(snapshot,"execute_before")) { return expiredWindow() }
                    run = now >= ServiceFields.number(snapshot,"execute_after")
                    snapshot = ServiceFields.set(snapshot,"status",JString(if (run) { "RUNNING" } else { "CONFIRMED" }))
                }
            } else if (name == "EXECUTE") {
                if (state != "CONFIRMED") { return invalidState() }
                if (now < ServiceFields.number(snapshot,"execute_after")) {
                    return ServiceJson.error(409,"NOT_YET_DUE","execution window has not opened")
                }
                if (now >= ServiceFields.number(snapshot,"execute_before")) { return expiredWindow() }
                run = true
                snapshot = ServiceFields.set(snapshot,"status",JString("RUNNING"))
            } else { throw ContractError("unknown service action") }
            history.add(JObject([("action_id",JString(aid)),("fingerprint",JString(fingerprint)),
                ("client_id",JString(clientId)),("accepted_at",JInt(now))]))
            snapshot = ServiceFields.set(snapshot,"history",JArray(history.toArray()))
            snapshot = ServiceFields.set(snapshot,"last_action_id",JString(aid))
            snapshot = ServiceFields.set(snapshot,"last_client_id",JString(clientId))
            snapshot = ServiceFields.set(snapshot,"last_action_at",JInt(now))
            record = repository.put(id,principal,ServiceFields.number(wrapper,"version"),JObject(snapshot),
                actions: [JObject([("action_id",JString(aid)),("fingerprint",JString(fingerprint)),
                    ("client_id",JString(clientId)),("accepted_at",JInt(now))])])
            if (!run) { return view(record) }
            // The execution fence is durable before entering any old Planner/Tool.
            return execute(record,principal)
        } catch (e: ServiceStoreFailure) { return storeError(e)
        } catch (_: Exception) { return ServiceJson.error(400,"INVALID_SERVICE_ACTION","invalid action or persistence response")
        } finally { mutex.unlock() }
    }

    private func execute(initial: JsonValue, principal: String): ServiceResponse {
        var record = initial
        var wrapper = ServiceFields.object(record)
        var snapshot = ServiceFields.object(ServiceFields.value(wrapper,"snapshot"))
        let id = ServiceFields.text(snapshot,"service_id")
        let steps = ServiceFields.array(ServiceFields.value(snapshot,"steps"))
        var succeeded: Int64 = 0
        var finalStatus = "SUCCESS"
        for (index in 0..steps.size) {
            let sf = ServiceFields.object(steps[index])
            if (ServiceFields.now() >= ServiceFields.number(snapshot,"execute_before")) {
                finalStatus = if (succeeded > 0) { "PARTIAL" } else { "EXPIRED" }
                break
            }
            let requestId = "svc_${id.size}_${id}_${ServiceFields.text(sf,"step_id")}"
            let request = AgentRequest(requestId,ServiceFields.text(sf,"device_id"),principal,ServiceFields.text(sf,"text"))
            var response = application.submitJson(JsonUtil.stringify(request.toValue()))
            if (response.status == 202) {
                response = application.authorizeJson(JsonUtil.stringify(JObject([
                    ("request_id",JString(requestId)),("principal",JString(principal)),("approved",JBool(true))])))
            }
            let result = JsonUtil.parse(response.body)
            let resultFields = ServiceFields.object(result)
            var status = "UNKNOWN"
            match (ServiceFields.optional(resultFields,"status")) {
                case JString(v) => status = v
                case _ => ()
            }
            steps[index] = JObject(ServiceFields.set(ServiceFields.set(sf,"status",JString(status)),"result",result))
            snapshot = ServiceFields.set(snapshot,"steps",JArray(steps))
            record = repository.put(id,principal,ServiceFields.number(wrapper,"version"),JObject(snapshot))
            wrapper = ServiceFields.object(record)
            if (status == "SUCCESS") { succeeded += 1
            } else {
                finalStatus = if (status == "UNKNOWN" || status == "RUNNING" || status == "PENDING_AUTHORIZATION") {
                    "UNKNOWN"
                } else if (succeeded > 0) { "PARTIAL" } else { "FAILED" }
                break
            }
        }
        snapshot = ServiceFields.set(snapshot,"status",JString(finalStatus))
        return view(repository.put(id,principal,ServiceFields.number(wrapper,"version"),JObject(snapshot)))
    }

    private func recover(record: JsonValue, principal: String): JsonValue {
        let f = ServiceFields.object(record)
        let snapshot = ServiceFields.object(ServiceFields.value(f,"snapshot"))
        if (ServiceFields.text(snapshot,"status") == "RUNNING") {
            // Single Agent instance: a persisted RUNNING here survived an interrupted execution.
            return repository.put(ServiceFields.text(snapshot,"service_id"),principal,
                ServiceFields.number(f,"version"),JObject(ServiceFields.set(snapshot,"status",JString("UNKNOWN"))))
        }
        return record
    }
    private func view(record: JsonValue, status!: UInt16 = 200): ServiceResponse {
        let wrapper = ServiceFields.object(record)
        let snapshot = ServiceFields.object(ServiceFields.value(wrapper,"snapshot"))
        let publicFields = ArrayList<(String,JsonValue)>()
        for ((k,v) in snapshot) {
            if (k != "history" && k != "create_fingerprint") { publicFields.add((k,v)) }
        }
        publicFields.add(("version",ServiceFields.value(wrapper,"version")))
        return ServiceResponse(status,JsonUtil.stringify(JObject(publicFields.toArray())))
    }
    private static func optionNumber(f: Array<(String,JsonValue)>, k: String, fallback: Int64): Int64 {
        match (ServiceFields.optional(f,k)) { case JNull => return fallback
            case JInt(v) => return v
            case _ => throw ContractError("integer required") }
    }
    private static func mismatch(): ServiceResponse { return ServiceJson.error(403,"PRINCIPAL_MISMATCH","client principal mismatch") }
    private static func invalidState(): ServiceResponse { return ServiceJson.error(409,"INVALID_SERVICE_STATE","action is invalid in this state") }
    private static func expiredWindow(): ServiceResponse { return ServiceJson.error(409,"EXECUTION_WINDOW_EXPIRED","missed execution window is not replayed") }
    private static func storeError(e: ServiceStoreFailure): ServiceResponse {
        return ServiceJson.error(if (e.status == 409) { 409 } else { 503 },
            if (e.status == 409) { "SERVICE_VERSION_CONFLICT" } else { "SERVICE_STORE_UNAVAILABLE" },e.message)
    }
}

public class ServiceClientIdentity {
    public let token: String
    public let principal: String
    public let client_id: String
    public init(token: String, principal: String, clientId: String) {
        if (token.size < 24 || token.contains("\n") || token.contains("\r")) { throw ContractError("client token requires at least 24 characters") }
        this.token = token
        this.principal = ServiceFields.identifier(principal,128)
        this.client_id = ServiceFields.identifier(clientId,64)
    }
    public static func parse(json: String): Array<ServiceClientIdentity> {
        let clients = ArrayList<ServiceClientIdentity>()
        let tokens = HashSet<String>()
        for (item in ServiceFields.array(JsonUtil.parse(json))) {
            let f = ServiceFields.object(item)
            JsonUtil.rejectUnknown(f,["token","principal","client_id"],"ServiceClient")
            let client = ServiceClientIdentity(ServiceFields.text(f,"token"),ServiceFields.text(f,"principal"),ServiceFields.text(f,"client_id"))
            if (tokens.contains(client.token) || clients.size >= 32) { throw ContractError("duplicate or too many service clients") }
            tokens.add(client.token)
            clients.add(client)
        }
        return clients.toArray()
    }
}
