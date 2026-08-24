// agent_runtime.cj —— 可复用 Product Agent 运行时组装。

package agent.runtime

import agent.adapter.*
import agent.contract.*
import agent.failure.*
import agent.memory.*
import agent.planner.*
import agent.tool.*

/// 一次 Planner/Tool 运行的可观察结果，供 CLI 与 HTTP Application 共用。
public class AgentRunResult {
    public let outcome: RunOutcome
    public let context: ExecutionContext
    public let graph: TaskGraph
    public let required_info: RequiredInfo

    public init(
        outcome: RunOutcome,
        context: ExecutionContext,
        graph: TaskGraph,
        required_info: RequiredInfo
    ) {
        this.outcome = outcome
        this.context = context
        this.graph = graph
        this.required_info = required_info
    }
}

/// AgentRuntime：组装 ContextPlanner / TaskPlanner / ToolRegistry /
/// FailureRouter / MemoryPipeline。HTTP 与 CLI 都只能从这里进入任务图。
public class AgentRuntime {
    public static func buildRegistry(adapter: DeviceAdapter): ToolRegistry {
        let reg = ToolRegistry()
        reg.register(GetStateTool(adapter))
        reg.register(GetProfileStateTool(adapter))
        reg.register(GetEnvStateTool(adapter))
        reg.register(SetLightTool(adapter))
        reg.register(SetControlModeTool(adapter))
        return reg
    }

    /// 无输出的正式运行入口，HTTP Application 使用该结果更新 TaskStore。
    public static func run(
        adapter: DeviceAdapter,
        input: InputClass,
        text: String,
        deviceId: String,
        policy: AutonomyPolicy,
        memory: MemoryPipeline
    ): AgentRunResult {
        let planner = ContextPlanner()
        let info = planner.determineRequiredInfo(input, text)
        let registry = AgentRuntime.buildRegistry(adapter)
        let ctx = ExecutionContext(input, deviceId, registry, memory, FailureRouter(), policy, RequestIds())
        let graph = TaskPlanner().plan(input, text, info, ctx)
        let outcome = TaskPlanner().execute(graph, ctx)
        return AgentRunResult(outcome, ctx, graph, info)
    }

    /// 兼容原 CLI/演示输出。
    public static func handle(
        adapter: DeviceAdapter,
        input: InputClass,
        text: String,
        deviceId: String,
        policy: AutonomyPolicy,
        memory: MemoryPipeline,
        label: String
    ): RunOutcome {
        let result = AgentRuntime.run(adapter, input, text, deviceId, policy, memory)
        println("  [" + label + "] 输入分类=" + input.toString() +
            " 所需信息: " + result.required_info.describe())
        println("  任务图: " + result.graph.describe())
        for (line in result.context.trace) {
            println("    " + line)
        }
        println("  结果: " + result.outcome.describe())
        println("  记忆(" + memory.count().toString() + "):")
        for (event in memory.all()) {
            println("    " + event.describe())
        }
        return result.outcome
    }

    public static func handleEvent(
        adapter: DeviceAdapter,
        event: DeviceEvent,
        deviceId: String,
        policy: AutonomyPolicy,
        memory: MemoryPipeline,
        label: String
    ): RunOutcome {
        let text = "event:" + event.name()
        let input = ContextPlanner().classifyInput(text)
        return AgentRuntime.handle(adapter, input, text, deviceId, policy, memory, label)
    }
}
