// task_store.cj —— 进程内幂等 TaskStore。

package agent.service

import std.collection.*
import std.sync.*

private class StoredTask {
    public let request: AgentRequest
    public let fingerprint: String
    public let record: TaskRecord
    public var authorization: Option<AuthorizationDecision> = None
    public var planner_started: Bool

    public init(request: AgentRequest, requiresAuthorization: Bool) {
        this.request = request
        fingerprint = request.fingerprint()
        let status = if (requiresAuthorization) {
            TaskStatus.PENDING_AUTHORIZATION
        } else {
            TaskStatus.RUNNING
        }
        let detail = if (requiresAuthorization) {
            "authorization required"
        } else {
            "read request running"
        }
        record = TaskRecord(request.request_id, request.device_id, status, detail, None, None)
        planner_started = !requiresAuthorization
    }
}

public enum ReserveResult {
    | Execute(TaskRecord)
    | Existing(TaskRecord)
    | Conflict
}

public enum AuthorizationResult {
    | Execute(AgentRequest, TaskRecord)
    | Existing(TaskRecord)
    | Denied(TaskRecord)
    | NotFound
    | PrincipalMismatch
    | Conflict
}

public class TaskStore {
    private let mutex: Mutex = Mutex()
    private var tasks: HashMap<String, StoredTask> = HashMap<String, StoredTask>()

    public init() {}

    /// 在进入任何 Planner/Tool 前占用 request_id。
    public func reserve(request: AgentRequest, requiresAuthorization: Bool): ReserveResult {
        mutex.lock()
        try {
            match (tasks.get(request.request_id)) {
                case Some(stored) =>
                    if (stored.fingerprint != request.fingerprint()) {
                        return ReserveResult.Conflict
                    }
                    return ReserveResult.Existing(stored.record.copy())
                case None =>
                    let stored = StoredTask(request, requiresAuthorization)
                    tasks.add(request.request_id, stored)
                    return ReserveResult.Execute(stored.record.copy())
            }
        } finally {
            mutex.unlock()
        }
    }

    /// 相同 decision 幂等；只有第一个匹配主体的 approve 能启动 Planner。
    public func authorize(decision: AuthorizationDecision): AuthorizationResult {
        mutex.lock()
        try {
            match (tasks.get(decision.request_id)) {
                case None => return AuthorizationResult.NotFound
                case Some(stored) =>
                    if (stored.request.principal != decision.principal) {
                        return AuthorizationResult.PrincipalMismatch
                    }
                    match (stored.authorization) {
                        case Some(previous) =>
                            if (!previous.sameAs(decision)) {
                                return AuthorizationResult.Conflict
                            }
                            return AuthorizationResult.Existing(stored.record.copy())
                        case None => ()
                    }
                    if (stored.record.status != TaskStatus.PENDING_AUTHORIZATION) {
                        return AuthorizationResult.Conflict
                    }
                    stored.authorization = Some(decision)
                    if (!decision.approved) {
                        stored.record.status = TaskStatus.DENIED
                        stored.record.detail = "authorization denied"
                        stored.record.outcome = Some("Denied")
                        return AuthorizationResult.Denied(stored.record.copy())
                    }
                    if (stored.planner_started) {
                        return AuthorizationResult.Existing(stored.record.copy())
                    }
                    stored.planner_started = true
                    stored.record.status = TaskStatus.RUNNING
                    stored.record.detail = "authorized; planner running"
                    return AuthorizationResult.Execute(stored.request, stored.record.copy())
            }
        } finally {
            mutex.unlock()
        }
    }

    public func complete(
        requestId: String,
        status: String,
        detail: String,
        outcome: Option<String>,
        snapshotJson: Option<String>
    ): TaskRecord {
        mutex.lock()
        try {
            match (tasks.get(requestId)) {
                case Some(stored) =>
                    stored.record.status = status
                    stored.record.detail = detail
                    stored.record.outcome = outcome
                    stored.record.snapshot_json = snapshotJson
                    return stored.record.copy()
                case None =>
                    return TaskRecord(requestId, "UNKNOWN", TaskStatus.FAILED,
                        "task disappeared", None, None)
            }
        } finally {
            mutex.unlock()
        }
    }

    public func get(requestId: String): Option<TaskRecord> {
        mutex.lock()
        try {
            match (tasks.get(requestId)) {
                case Some(stored) => return Some(stored.record.copy())
                case None => return None
            }
        } finally {
            mutex.unlock()
        }
    }

    public func count(): Int64 {
        mutex.lock()
        try {
            return tasks.size
        } finally {
            mutex.unlock()
        }
    }
}
