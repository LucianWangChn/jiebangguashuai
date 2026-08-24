// get_env_state_tool.cj —— get_env_state 工具（agent.tool 包）
//
// 读取异构温湿度节点的 EnvDeviceSnapshot，走 Agent -> Gateway。
// 只读、无副作用；STALE 快照不得作为当前事实。
// 源码已写；Cangjie 集成与构建验证待后续轮次，当前保持 PARTIAL。

package agent.tool

import agent.adapter.*
import agent.contract.*

public class GetEnvStateTool <: AgentTool {
    private let adapter: DeviceAdapter

    public init(adapter: DeviceAdapter) {
        this.adapter = adapter
    }

    public func name(): String {
        return "get_env_state"
    }

    public func descriptor(): ToolDescriptor {
        return ToolDescriptor(
            "get_env_state",
            "device_id: string",
            "EnvDeviceSnapshot",
            RiskLevel.ReadOnly,
            "Gateway GET /v1/devices/{device_id}/state; STALE -> 不作为当前事实"
        )
    }

    public func get(deviceId: String): EnvDeviceSnapshot {
        return adapter.getEnvState(deviceId)
    }
}
