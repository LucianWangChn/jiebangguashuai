package agent.test
import agent.adapter.*
import agent.internal.*
import agent.service.*

private class ServiceProtocolTransport <: GatewayTransport {
    public var body: String = ""
    public var unavailable: Bool = false
    public init() {}
    public func request(method: String, path: String, body: Option<String>, accept: String): GatewayHttpResponse {
        if (unavailable) { throw ContractError("offline fixture") }
        return GatewayHttpResponse(200,this.body)
    }
    public func subscribe(path: String, onEvent: (String,String)->Unit,
        onConnected: ()->Bool): GatewayEventSubscription { throw ContractError("unused") }
}

public class TestDurableService {
    private static func validRecord(): String {
        let snapshot = JObject([
            ("service_id",JString("s")),("principal",JString("owner")),("plan_revision",JInt(1)),
            ("nonce",JString("confirmation-reference")),("create_fingerprint",JString("original-plan")),
            ("status",JString("PENDING_CONFIRMATION")),("confirmation_expires_at",JInt(100)),
            ("execute_after",JInt(1)),("execute_before",JInt(200)),("history",JArray([])),
            ("last_action_id",JNull),("steps",JArray([JObject([
                ("step_id",JString("light")),("device_id",JString("room_node_01")),
                ("text",JString("开灯")),("status",JString("PENDING")),("result",JNull)])]))])
        return JsonUtil.stringify(JObject([("service_id",JString("s")),("principal",JString("owner")),
            ("version",JInt(1)),("snapshot",snapshot)]))
    }
    private static func unavailable(operation: ()->Unit): Bool {
        try { operation(); return false
        } catch (e: ServiceStoreFailure) { return e.status == 503
        } catch (_: Exception) { return false }
    }
    public static func run(): Int64 {
        let h = TestHarness()
        let transport = ServiceProtocolTransport()
        let repository = DurableServiceRepository(transport)
        transport.unavailable = true
        h.check(unavailable({ => let _ = repository.get("s","owner") }),"durable: backend transport outage is 503")
        transport.unavailable = false
        transport.body = "not-json"
        h.check(unavailable({ => let _ = repository.get("s","owner") }),"durable: malformed storage response fails closed")
        transport.body = "{\"service_id\":\"s\",\"principal\":\"other\",\"version\":1," +
            "\"snapshot\":{\"service_id\":\"s\",\"principal\":\"owner\"}}"
        h.check(unavailable({ => let _ = repository.get("s","owner") }),"durable: mismatched response principal rejected")
        transport.body = "{\"service_id\":\"s\",\"principal\":\"owner\",\"version\":1," +
            "\"snapshot\":{\"service_id\":\"other\",\"principal\":\"owner\"}}"
        h.check(unavailable({ => let _ = repository.get("s","owner") }),"durable: mismatched snapshot identity rejected")
        transport.body = "{\"service_id\":\"s\",\"principal\":\"owner\",\"version\":1," +
            "\"snapshot\":{\"service_id\":\"s\",\"principal\":\"owner\"}}"
        h.check(unavailable({ => let _ = repository.get("s","owner") }),"durable: incomplete stored task is a 503 backend error")
        transport.body = validRecord()
        h.check(repository.get("s","owner").isSome(),"durable: complete identity-bound storage response accepted")
        h.check(unavailable({ => let _ = repository.put("s","owner",1,JObject([])) }),
            "durable: commit must advance the expected CAS version")
        let badId = try { let _ = ServiceFields.identifier("_s",40); false
            } catch (_: Exception) { true }
        h.check(badId,"durable: Agent identifier matches Gateway leading-character rule")
        return h.summary("DurableService")
    }
}
