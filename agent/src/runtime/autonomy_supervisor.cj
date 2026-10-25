// autonomy_supervisor.cj —— Product Agent 常驻自治监督器。
//
// 设计目标：
//   1. Product Agent 启动后由正式 DeviceAdapter.subscribeEvents() 订阅事件；
//   2. 后台心跳持续 getState()，ONLINE 才允许自治，STALE/OFFLINE 一律挂起；
//   3. 恢复 ONLINE 后先完成一次 fresh snapshot resync，再恢复事件自治；
//   4. 只把 motion false->true 作为首个决赛自治触发，真正设备命令仍只能经过
//      AgentRuntime -> Planner -> Tool -> DeviceAdapter，Supervisor 自己不发设备命令；
//   5. 自治策略可动态启停，便于“按我的习惯来”启用 Agent 级自动灯光。

package agent.runtime

import agent.adapter.*
import agent.contract.*
import agent.internal.*
import agent.memory.*
import agent.planner.*
import std.sync.*
import std.time.*

public class AutonomyStatus {
    public let running: Bool
    public let enabled: Bool
    public let availability: String
    public let autonomy: String
    public let reason: String
    public let subscription_active: Bool
    public let resync_count: Int64
    public let event_count: Int64
    public let run_count: Int64
    public let last_event: String
    public let last_outcome: String

    public init(
        running: Bool,
        enabled: Bool,
        availability: String,
        autonomy: String,
        reason: String,
        subscription_active: Bool,
        resync_count: Int64,
        event_count: Int64,
        run_count: Int64,
        last_event: String,
        last_outcome: String
    ) {
        this.running = running
        this.enabled = enabled
        this.availability = availability
        this.autonomy = autonomy
        this.reason = reason
        this.subscription_active = subscription_active
        this.resync_count = resync_count
        this.event_count = event_count
        this.run_count = run_count
        this.last_event = last_event
        this.last_outcome = last_outcome
    }

    public func toJson(): String {
        return JsonUtil.stringify(JObject([
            ("running", JBool(running)),
            ("enabled", JBool(enabled)),
            ("availability", JString(availability)),
            ("autonomy", JString(autonomy)),
            ("reason", JString(reason)),
            ("subscription_active", JBool(subscription_active)),
            ("resync_count", JInt(resync_count)),
            ("event_count", JInt(event_count)),
            ("run_count", JInt(run_count)),
            ("last_event", JString(last_event)),
            ("last_outcome", JString(last_outcome))
        ]))
    }
}

/// 长驻自治监督器。它只负责事件唤醒、状态新鲜度闸门和恢复同步；
/// 所有真实动作仍由 AgentRuntime 的正式任务图执行。
public class AutonomySupervisor {
    private let adapter: DeviceAdapter
    private let deviceId: String
    private let heartbeatPeriodMs: Int64
    private let memory: MemoryPipeline = MemoryPipeline()
    private let policy: AutonomyPolicy = AutonomyPolicy()
    private let mutex: Mutex = Mutex()

    private var running: Bool = false
    private var enabled: Bool = false
    private var subscriptionActive: Bool = false
    private var availability: String = "UNKNOWN"
    private var autonomy: String = "SUSPENDED"
    private var reason: String = "not started"
    private var resyncCount: Int64 = 0
    private var eventCount: Int64 = 0
    private var runCount: Int64 = 0
    private var lastEvent: String = ""
    private var lastOutcome: String = "NOT_RUN"

    public init(
        adapter: DeviceAdapter,
        deviceId: String,
        enabled!: Bool = false,
        heartbeatPeriodMs!: Int64 = 1000
    ) {
        this.adapter = adapter
        this.deviceId = deviceId
        this.enabled = enabled
        this.heartbeatPeriodMs = if (heartbeatPeriodMs < 200) { 200 } else { heartbeatPeriodMs }
        if (enabled) {
            policy.allow(deviceId)
        }
    }

    /// 启动后台心跳。重复调用幂等。
    public func start(): Unit {
        var shouldStart = false
        mutex.lock()
        try {
            if (!running) {
                running = true
                reason = if (enabled) { "starting" } else { "autonomy disabled" }
                shouldStart = true
            }
        } finally {
            mutex.unlock()
        }
        if (!shouldStart) {
            return
        }
        let _ = refreshNow()
        if (isEnabled()) {
            ensureSubscription()
        }
        spawn { heartbeatLoop() }
    }

    /// 停止后台自治并取消事件订阅。
    public func stop(): Unit {
        var needUnsubscribe = false
        mutex.lock()
        try {
            running = false
            enabled = false
            autonomy = "SUSPENDED"
            reason = "stopped"
            needUnsubscribe = subscriptionActive
            subscriptionActive = false
        } finally {
            mutex.unlock()
        }
        if (needUnsubscribe) {
            try {
                adapter.unsubscribeEvents(deviceId)
            } catch (_: Exception) {
                ()
            }
        }
    }

    /// 动态启停 Agent 级自治。启用时会建立事件订阅；禁用时立即退订。
    public func setEnabled(value: Bool): AutonomyStatus {
        if (value) {
            policy.allow(deviceId)
        }
        var needStart = false
        var needUnsubscribe = false
        mutex.lock()
        try {
            enabled = value
            if (!value) {
                autonomy = "SUSPENDED"
                reason = "autonomy disabled"
                needUnsubscribe = subscriptionActive
                subscriptionActive = false
            } else if (!running) {
                needStart = true
            }
        } finally {
            mutex.unlock()
        }
        if (needUnsubscribe) {
            try {
                adapter.unsubscribeEvents(deviceId)
            } catch (_: Exception) {
                ()
            }
        }
        if (needStart) {
            start()
        } else if (value) {
            let _ = refreshNow()
            ensureSubscription()
        }
        return status()
    }

    /// 立即读取一次 Gateway 快照。该方法同时作为心跳状态机的核心。
    public func refreshNow(): AutonomyStatus {
        try {
            let snapshot = adapter.getState(deviceId)
            let nextAvailability = snapshot.gateway.availability.toString()
            mutex.lock()
            try {
                availability = nextAvailability
                if (!enabled) {
                    autonomy = "SUSPENDED"
                    reason = "autonomy disabled"
                } else if (!(snapshot.gateway.availability == Availability.ONLINE)) {
                    autonomy = "SUSPENDED"
                    reason = "device state is " + nextAvailability
                } else if (!subscriptionActive) {
                    autonomy = "SUSPENDED"
                    reason = "fresh ONLINE snapshot; waiting for event subscription"
                } else {
                    if (autonomy != "ENABLED") {
                        resyncCount += 1
                    }
                    autonomy = "ENABLED"
                    reason = "fresh ONLINE snapshot; event subscription active"
                }
            } finally {
                mutex.unlock()
            }
        } catch (e: Exception) {
            mutex.lock()
            try {
                availability = "OFFLINE"
                autonomy = "SUSPENDED"
                reason = "snapshot unavailable: " + e.message
            } finally {
                mutex.unlock()
            }
        }
        return status()
    }

    public func status(): AutonomyStatus {
        mutex.lock()
        try {
            return AutonomyStatus(
                running,
                enabled,
                availability,
                autonomy,
                reason,
                subscriptionActive,
                resyncCount,
                eventCount,
                runCount,
                lastEvent,
                lastOutcome
            )
        } finally {
            mutex.unlock()
        }
    }

    private func heartbeatLoop(): Unit {
        while (isRunning()) {
            sleep(heartbeatPeriodMs * Duration.millisecond)
            if (!isRunning()) {
                return
            }
            let _ = refreshNow()
            if (isEnabled() && !isSubscriptionActive()) {
                ensureSubscription()
            }
        }
    }

    private func ensureSubscription(): Unit {
        if (!isRunning() || !isEnabled() || isSubscriptionActive()) {
            return
        }
        try {
            adapter.subscribeEvents(deviceId, { event: DeviceEvent => onEvent(event) })
            mutex.lock()
            try {
                subscriptionActive = true
            } finally {
                mutex.unlock()
            }
            // 订阅成功后必须再读一次 fresh snapshot，禁止“订阅成功=状态新鲜”。
            let _ = refreshNow()
        } catch (e: Exception) {
            mutex.lock()
            try {
                subscriptionActive = false
                autonomy = "SUSPENDED"
                reason = "event subscription unavailable: " + e.message
            } finally {
                mutex.unlock()
            }
        }
    }

    private func onEvent(event: DeviceEvent): Unit {
        mutex.lock()
        try {
            eventCount += 1
        } finally {
            mutex.unlock()
        }

        // 首个决赛自治场景只接受 PIR false->true。其他事件只作为可观察信号，
        // 防止 brightness/light_reported/control_mode 变化反向触发新的设备动作。
        if (!isMotionEntry(event)) {
            return
        }
        mutex.lock()
        try {
            // last_event 表示最近一次真正唤醒自治 Planner 的事件，而不是 Planner
            // 自己执行后产生的 light_reported_changed 回声。
            lastEvent = event.name()
        } finally {
            mutex.unlock()
        }

        let current = refreshNow()
        if (!current.running || !current.enabled || current.autonomy != "ENABLED") {
            mutex.lock()
            try {
                lastOutcome = "NO_ACTION_" + current.autonomy
            } finally {
                mutex.unlock()
            }
            return
        }

        // 自治事件没有人工逐次确认，因此必须在每次动作前再次验证正式 Gateway
        // 控制权；不是 control_owner=agent 时 fail closed。
        try {
            adapter.requireCommandAdmission()
        } catch (e: Exception) {
            mutex.lock()
            try {
                autonomy = "SUSPENDED"
                reason = "Gateway command admission failed: " + e.message
                lastOutcome = "ADMISSION_REJECTED"
            } finally {
                mutex.unlock()
            }
            return
        }

        let run = try {
            AgentRuntime.run(
                adapter,
                InputClass.AutonomousEvent,
                "event:" + event.name(),
                deviceId,
                policy,
                memory
            )
        } catch (e: Exception) {
            mutex.lock()
            try {
                lastOutcome = "ABORTED: " + e.message
            } finally {
                mutex.unlock()
            }
            return
        }
        mutex.lock()
        try {
            runCount += 1
            lastOutcome = run.outcome.describe()
        } finally {
            mutex.unlock()
        }
    }

    private func isMotionEntry(event: DeviceEvent): Bool {
        match (event) {
            case DeviceEvent.MotionChanged(value) => return !value.data.from && value.data.to
            case _ => return false
        }
    }

    private func isRunning(): Bool {
        mutex.lock()
        try {
            return running
        } finally {
            mutex.unlock()
        }
    }

    private func isEnabled(): Bool {
        mutex.lock()
        try {
            return enabled
        } finally {
            mutex.unlock()
        }
    }

    private func isSubscriptionActive(): Bool {
        mutex.lock()
        try {
            return subscriptionActive
        } finally {
            mutex.unlock()
        }
    }
}