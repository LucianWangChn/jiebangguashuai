// test_utils.cj —— 三种 Agent 最小场景自动化测试的公共辅助（agent.test 包）
//
// 对应 DEVICE_CONTRACT.md 第 18 节（三种 Agent 最小测试场景）与第 20 节
// （软件侧最小实现要求之一：三种 Agent 最小场景测试）。
//
// 为什么本文件不依赖 agent 包（src/main.cj）：
//   package agent 以可执行文件形式构建（build.ps1 第 8 步），不产出静态库，
//   因此 agent.test 无法 import agent.*（Demo / AgentRuntime / Scenarios /
//   EventCapture 均在其内）。本文件在 agent.test 包内提供等价运行时组装：
//     - runGraph / runEvent：复刻 AgentRuntime.handle / handleEvent 的流程
//       （ContextPlanner 分类 → RequiredInfo → TaskPlanner 任务图 → 执行）；
//     - StaleSnapshotAdapter：包装 MockDeviceAdapter，使 get_state 返回 STALE
//       快照，用于验证「STALE 不得自治决策」绝对规则（契约第 5 节 / 第 18 节 B/C）。
//
// 证据边界（AGENTS.md / DEVICE_CONTRACT 第 22 节）：
//   本测试全部运行在 Mock 层，断言中的 reported.power / SUCCESS 只到 E1
//   （软件层回读），任何 PASS 都不构成 E4/E5 实体证据。

package agent.test

import agent.contract.*
import agent.adapter.*
import agent.tool.*
import agent.planner.*
import agent.failure.*
import agent.memory.*
import std.collection.*
import std.sync.*

/// 断言工具：累加总数与失败数，输出 [PASS]/[FAIL]，最后输出场景摘要。
public class TestHarness {
    public var total: Int64 = 0
    public var failures: Int64 = 0

    public init() {}

    public func check(ok: Bool, name: String): Unit {
        total += 1
        if (ok) {
            println("[PASS] " + name)
            return
        }
        println("[FAIL] " + name)
        failures += 1
    }

    /// 输出摘要并返回本场景失败数（供入口累加为退出码）。
    public func summary(label: String): Int64 {
        println("---- " + label + ": " + (total - failures).toString() + "/" + total.toString() + " passed")
        return failures
    }
}

/// 场景夹具：新鲜 Mock 设备 + 记忆管道 + 自治策略。
/// authorized=true 时把 deviceId 加入自治名单（场景 C 的「检查授权」）。
public class Fixture {
    public let deviceId: String
    public let adapter: MockDeviceAdapter
    public let memory: MemoryPipeline
    public let policy: AutonomyPolicy

    public init(deviceId: String, authorized: Bool) {
        this.deviceId = deviceId
        adapter = MockDeviceAdapter(deviceId)
        memory = MemoryPipeline()
        policy = AutonomyPolicy()
        if (authorized) {
            policy.allow(deviceId)
        }
    }
}

/// 一次任务图运行的共享结果：执行上下文（含 outcome / trace / memory 记录）+ 任务图。
public struct GraphRun {
    public let ctx: ExecutionContext
    public let graph: TaskGraph

    public init(ctx: ExecutionContext, graph: TaskGraph) {
        this.ctx = ctx
        this.graph = graph
    }
}

/// 测试辅助：复刻 AgentRuntime 的统一入口与事件入口，加上图/轨迹/记忆查询。
public class TestUtils {
    /// 复刻 AgentRuntime.handle：分类 → 所需信息 → 任务图 → 执行。
    public static func runGraph(
        adapter: DeviceAdapter,
        input: InputClass,
        text: String,
        deviceId: String,
        policy: AutonomyPolicy,
        memory: MemoryPipeline
    ): GraphRun {
        let planner = ContextPlanner()
        let info = planner.determineRequiredInfo(input, text)
        let registry = ToolRegistry()
        registry.register(GetStateTool(adapter))
        registry.register(SetLightTool(adapter))
        registry.register(SetControlModeTool(adapter))
        let ctx = ExecutionContext(input, deviceId, registry, memory, FailureRouter(), policy, RequestIds())
        let graph = TaskPlanner().plan(input, text, info, ctx)
        let _ = TaskPlanner().execute(graph, ctx)
        return GraphRun(ctx, graph)
    }

    /// 复刻 AgentRuntime.handleEvent：事件文本 → 分类 → 处理。
    public static func runEvent(
        adapter: DeviceAdapter,
        ev: DeviceEvent,
        deviceId: String,
        policy: AutonomyPolicy,
        memory: MemoryPipeline
    ): GraphRun {
        let text = "event:" + ev.name()
        let input = ContextPlanner().classifyInput(text)
        return runGraph(adapter, input, text, deviceId, policy, memory)
    }

    /// 任务图步骤 id 列表（按声明顺序，即执行拓扑顺序）。
    public static func stepIds(g: TaskGraph): ArrayList<String> {
        let out = ArrayList<String>()
        for (s in g.steps) {
            out.add(s.id)
        }
        return out
    }

    public static func sameIds(actual: ArrayList<String>, expected: Array<String>): Bool {
        if (actual.size != expected.size) {
            return false
        }
        for (i in 0..actual.size) {
            if (actual[i] != expected[i]) {
                return false
            }
        }
        return true
    }

    /// 执行轨迹是否包含指定片段（如 "set_light(ON) -> SUCCESS"）。
    public static func traceHas(ctx: ExecutionContext, fragment: String): Bool {
        for (t in ctx.trace) {
            if (t.contains(fragment)) {
                return true
            }
        }
        return false
    }

    public static func memHasSource(mem: MemoryPipeline, source: String): Bool {
        return mem.bySource(source).size > 0
    }

    public static func memHasDetail(mem: MemoryPipeline, fragment: String): Bool {
        for (e in mem.all()) {
            if (e.detail.contains(fragment)) {
                return true
            }
        }
        return false
    }

    // ---- RunOutcome 匹配（带 payload 的枚举分支不能直接用 ==，须用 match）----

    public static func isCompleted(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.Completed => true
            case _ => false
        }
    }

    public static func isNoOp(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.NoOp(_) => true
            case _ => false
        }
    }

    public static func isClarified(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.Clarified(_) => true
            case _ => false
        }
    }

    public static func isEscalated(o: RunOutcome): Bool {
        match (o) {
            case RunOutcome.Escalated(_) => true
            case _ => false
        }
    }
}

/// 事件捕获器：线程安全记录订阅收到的 DeviceEvent（等价 main.cj 的 EventCapture，
/// 因 package agent 不可 import 而在此复刻）。
public class TestEventCapture {
    private let mutex: Mutex = Mutex()
    private var events: ArrayList<DeviceEvent> = ArrayList<DeviceEvent>()

    public init() {}

    public func record(event: DeviceEvent): Unit {
        mutex.lock()
        try {
            events.add(event)
        } finally {
            mutex.unlock()
        }
    }

    public func count(): Int64 {
        mutex.lock()
        try {
            return events.size
        } finally {
            mutex.unlock()
        }
    }

    /// 取最后一个指定名称的事件（如 "motion_changed"）。
    public func lastByName(name: String): Option<DeviceEvent> {
        mutex.lock()
        try {
            var found: Option<DeviceEvent> = None
            for (e in events) {
                if (e.name() == name) {
                    found = Some(e)
                }
            }
            return found
        } finally {
            mutex.unlock()
        }
    }
}

/// STALE 快照适配器：包装 MockDeviceAdapter，仅把 get_state 返回的可用性改写为
/// STALE（last_state_age_ms=18420 > 15000，契约第 5 节），其余方法原样委托。
/// 用于验证「STALE/OFFLINE 不得做自治决策」：模糊需求 → 升级人工；事件 → 不执行。
public class StaleSnapshotAdapter <: DeviceAdapter {
    private let inner: MockDeviceAdapter

    public init(inner: MockDeviceAdapter) {
        this.inner = inner
    }

    public func getProfileState(deviceId: String): ProfileDeviceSnapshot {
        return ProfileDeviceSnapshot.Lighting(getState(deviceId))
    }

    public func getState(deviceId: String): DeviceSnapshot {
        let snap = inner.getState(deviceId)
        return DeviceSnapshot(snap.device, GatewayState(Availability.STALE, 18420, None))
    }

    public func getEnvState(deviceId: String): EnvDeviceSnapshot {
        return inner.getEnvState(deviceId)
    }

    public func requireCommandAdmission(): Unit {
        inner.requireCommandAdmission()
    }

    public func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult {
        return inner.setLight(deviceId, power, requestId)
    }

    public func setControlMode(deviceId: String, mode: ControlMode, requestId: String): ToolExecutionResult {
        return inner.setControlMode(deviceId, mode, requestId)
    }

    public func subscribeEvents(deviceId: String, callback: (DeviceEvent) -> Unit): Unit {
        inner.subscribeEvents(deviceId, callback)
    }

    public func unsubscribeEvents(deviceId: String): Unit {
        inner.unsubscribeEvents(deviceId)
    }
}
