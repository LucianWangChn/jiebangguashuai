// product_agent_application.cj —— HTTP Handler 之后的唯一应用边界。

package agent.service

import agent.adapter.*
import agent.contract.*
import agent.internal.*
import agent.memory.*
import agent.planner.*
import agent.runtime.*

private enum ServiceIntent {
    | ReadSnapshot
    | ReadEnvironment
    | NeedsInput(String)
    | RunPlanner(InputClass)
}

/// HTTP 层不决定 Gateway endpoint 或 Device Command，只把已验证请求交给该 Planner。
private class ServiceIntentPlanner {
    public init() {}

    public func plan(text: String): ServiceIntent {
        let normalized = text.trimAscii()
        if (ExplicitCommandParser.hasNegation(normalized)) {
            return ServiceIntent.NeedsInput(
                "negated device actions are not executed; state the desired final state explicitly")
        }
        if (containsAny(normalized,
            ["温度", "湿度", "温湿度", "热", "冷", "潮湿", "干燥",
             "temperature", "humidity", "environment"])) {
            return ServiceIntent.ReadEnvironment
        }
        if (normalized.contains("灯") && ExplicitCommandParser.isQuestion(normalized)) {
            return ServiceIntent.ReadSnapshot
        }
        if (containsAny(normalized,
            ["状态", "快照", "查看", "查询", "读取", "多少", "snapshot", "state", "read"])) {
            return ServiceIntent.ReadSnapshot
        }
        match (ExplicitCommandParser.parse(normalized)) {
            case Some(_) => return ServiceIntent.RunPlanner(InputClass.ExplicitCommand)
            case None => ()
        }
        if (containsAny(normalized, ["暗", "黑", "看不清", "太亮", "有点亮"])) {
            // 现有模糊亮度 Planner 可能触发灯控，因此仍必须先进入授权门。
            return ServiceIntent.RunPlanner(InputClass.FuzzyRequest)
        }
        return ServiceIntent.NeedsInput("request is outside the currently registered device capabilities")
    }

    private static func containsAny(text: String, keywords: Array<String>): Bool {
        for (keyword in keywords) {
            if (text.contains(keyword)) {
                return true
            }
        }
        return false
    }
}

public class ProductAgentApplication {
    private let adapter: DeviceAdapter
    private let store: TaskStore
    private let intentPlanner: ServiceIntentPlanner = ServiceIntentPlanner()

    public init(adapter: DeviceAdapter, store!: TaskStore = TaskStore()) {
        this.adapter = adapter
        this.store = store
    }

    public func submitJson(json: String): ServiceResponse {
        let request = try {
            AgentRequest.fromJson(json)
        } catch (e: Exception) {
            return ServiceJson.error(400, "INVALID_REQUEST", e.message)
        }
        let intent = intentPlanner.plan(request.text)
        let requiresAuthorization = match (intent) {
            case ServiceIntent.RunPlanner(_) => true
            case _ => false
        }
        match (store.reserve(request, requiresAuthorization)) {
            case ReserveResult.Conflict =>
                return ServiceJson.error(409, "REQUEST_ID_CONFLICT",
                    "request_id was already used with different request content")
            case ReserveResult.Existing(record) =>
                return ServiceJson.task(responseStatus(record), record)
            case ReserveResult.Execute(record) =>
                if (requiresAuthorization) {
                    return ServiceJson.task(202, record)
                }
                return executeRead(request, intent)
        }
    }

    public func authorizeJson(json: String): ServiceResponse {
        let decision = try {
            AuthorizationDecision.fromJson(json)
        } catch (e: Exception) {
            return ServiceJson.error(400, "INVALID_AUTHORIZATION", e.message)
        }
        match (store.authorize(decision)) {
            case AuthorizationResult.NotFound =>
                return ServiceJson.error(404, "TASK_NOT_FOUND", "request_id is unknown")
            case AuthorizationResult.PrincipalMismatch =>
                return ServiceJson.error(403, "PRINCIPAL_MISMATCH",
                    "authorization principal does not match the request principal")
            case AuthorizationResult.Conflict =>
                return ServiceJson.error(409, "AUTHORIZATION_CONFLICT",
                    "authorization conflicts with the stored task decision")
            case AuthorizationResult.Existing(record) =>
                return ServiceJson.task(responseStatus(record), record)
            case AuthorizationResult.Denied(record) =>
                return ServiceJson.task(200, record)
            case AuthorizationResult.Execute(request, _) =>
                return executeAction(request)
        }
    }

    public func task(requestId: String): ServiceResponse {
        let normalized = requestId.trimAscii()
        if (normalized.isEmpty() || normalized.size > 128) {
            return ServiceJson.error(400, "INVALID_REQUEST", "request_id query is required")
        }
        match (store.get(normalized)) {
            case Some(record) => return ServiceJson.task(200, record)
            case None => return ServiceJson.error(404, "TASK_NOT_FOUND", "request_id is unknown")
        }
    }

    public func snapshot(deviceId: String): ServiceResponse {
        let normalized = deviceId.trimAscii()
        if (normalized.isEmpty() || normalized.size > 128) {
            return ServiceJson.error(400, "INVALID_REQUEST", "device_id query is required")
        }
        try {
            let registry = AgentRuntime.buildRegistry(adapter)
            let snapshot = registry.getProfileStateTool().get(normalized)
            if (!(snapshot.availability() == Availability.ONLINE)) {
                return ServiceJson.error(409, "SNAPSHOT_NOT_FRESH",
                    "Gateway snapshot is ${snapshot.availability().toString()}")
            }
            return ServiceResponse(200, snapshotEnvelope(snapshot))
        } catch (e: Exception) {
            return ServiceJson.error(502, "SNAPSHOT_UNAVAILABLE", e.message)
        }
    }

    public func taskCount(): Int64 {
        return store.count()
    }

    private func executeRead(request: AgentRequest, intent: ServiceIntent): ServiceResponse {
        match (intent) {
            case ServiceIntent.NeedsInput(detail) =>
                let record = store.complete(
                    request.request_id,
                    TaskStatus.NEEDS_INPUT,
                    detail,
                    Some("NeedsInput"),
                    None
                )
                return ServiceJson.task(200, record)
            case _ => ()
        }
        try {
            // ServiceIntentPlanner 已完成应用意图规划；读取仍必须经 ToolRegistry/Adapter。
            let registry = AgentRuntime.buildRegistry(adapter)
            var snapshot: ProfileDeviceSnapshot
            match (intent) {
                case ServiceIntent.ReadEnvironment =>
                    snapshot = ProfileDeviceSnapshot.Environment(
                        registry.getEnvStateTool().get(request.device_id))
                case ServiceIntent.ReadSnapshot =>
                    snapshot = registry.getProfileStateTool().get(request.device_id)
                case _ =>
                    throw ContractError("read execution received a non-read intent")
            }
            if (!(snapshot.availability() == Availability.ONLINE)) {
                let record = store.complete(
                    request.request_id,
                    TaskStatus.FAILED,
                    "snapshot is ${snapshot.availability().toString()}; not current fact",
                    Some("ReadRejected"),
                    None
                )
                return ServiceJson.task(200, record)
            }
            let envelope = snapshotEnvelope(snapshot)
            let record = store.complete(
                request.request_id,
                TaskStatus.SUCCESS,
                "read request completed through ToolRegistry and DeviceAdapter",
                Some("Completed"),
                Some(envelope)
            )
            return ServiceJson.task(200, record)
        } catch (e: Exception) {
            let record = store.complete(
                request.request_id,
                TaskStatus.FAILED,
                "read request failed: ${e.message}",
                Some("Aborted"),
                None
            )
            return ServiceJson.task(200, record)
        }
    }

    private func executeAction(request: AgentRequest): ServiceResponse {
        try {
            // 授权通过后仍由正式 Adapter 执行 Gateway control_owner 准入检查。
            adapter.requireCommandAdmission()
        } catch (e: Exception) {
            let record = store.complete(
                request.request_id,
                TaskStatus.FAILED,
                "Gateway command admission failed: ${e.message}",
                Some("Aborted"),
                None
            )
            return ServiceJson.task(200, record)
        }

        let policy = AutonomyPolicy()
        policy.allow(request.device_id)
        let memory = MemoryPipeline()
        var input: InputClass
        match (intentPlanner.plan(request.text)) {
            case ServiceIntent.RunPlanner(planned) => input = planned
            case _ =>
                let failed = store.complete(
                    request.request_id,
                    TaskStatus.FAILED,
                    "authorized task no longer maps to a registered action",
                    Some("Aborted"),
                    None
                )
                return ServiceJson.task(200, failed)
        }
        let run = try {
            AgentRuntime.run(adapter, input, request.text, request.device_id, policy, memory)
        } catch (e: Exception) {
            let failed = store.complete(
                request.request_id,
                TaskStatus.FAILED,
                "Planner execution failed: ${e.message}",
                Some("Aborted"),
                None
            )
            return ServiceJson.task(200, failed)
        }

        let mapped = mapOutcome(run)
        let snapshotJson = finalSnapshot(run)
        let record = store.complete(
            request.request_id,
            mapped.status,
            mapped.detail,
            Some(run.outcome.describe()),
            snapshotJson
        )
        return ServiceJson.task(200, record)
    }

    private func finalSnapshot(run: AgentRunResult): Option<String> {
        match (run.context.snapshot) {
            case Some(snapshot) =>
                if (snapshot.gateway.availability == Availability.ONLINE) {
                    return Some(snapshotEnvelope(ProfileDeviceSnapshot.Lighting(snapshot)))
                }
                return None
            case None => return None
        }
    }

    private func mapOutcome(run: AgentRunResult): OutcomeMapping {
        match (run.outcome) {
            case RunOutcome.Completed =>
                return OutcomeMapping(TaskStatus.SUCCESS, "Planner, Tool and readback completed")
            case RunOutcome.CompletedWithWarning(detail) =>
                return OutcomeMapping(TaskStatus.SUCCESS, detail)
            case RunOutcome.NoOp(detail) =>
                return OutcomeMapping(TaskStatus.SUCCESS, detail)
            case RunOutcome.Clarified(detail) =>
                return OutcomeMapping(TaskStatus.NEEDS_INPUT, detail)
            case RunOutcome.Escalated(detail) =>
                if (run.context.unknown_occurred || detail.contains("UNKNOWN") || detail.contains("回读")) {
                    return OutcomeMapping(TaskStatus.UNKNOWN, detail)
                }
                return OutcomeMapping(TaskStatus.FAILED, detail)
            case RunOutcome.Aborted(detail) =>
                return OutcomeMapping(TaskStatus.FAILED, detail)
            case RunOutcome.Pending =>
                return OutcomeMapping(TaskStatus.UNKNOWN, "Planner returned Pending")
        }
    }

    private static func responseStatus(record: TaskRecord): UInt16 {
        if (record.status == TaskStatus.PENDING_AUTHORIZATION || record.status == TaskStatus.RUNNING) {
            return 202
        }
        return 200
    }

    private static func snapshotEnvelope(snapshot: ProfileDeviceSnapshot): String {
        return JsonUtil.stringify(JObject([
            ("device_id", JString(snapshot.deviceId())),
            ("profile", JString(snapshot.profile())),
            ("schema_version", JString(snapshot.schemaVersion())),
            ("snapshot", snapshot.toValue())
        ]))
    }
}

private struct OutcomeMapping {
    public let status: String
    public let detail: String

    public init(status: String, detail: String) {
        this.status = status
        this.detail = detail
    }
}
