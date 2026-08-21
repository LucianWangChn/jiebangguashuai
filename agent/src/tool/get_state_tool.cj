// get_state_tool.cj —— get_state Tool（agent.tool 包）
//
// 契约 15.1：get_state(device_id) -> DeviceSnapshot。
// 只读、无副作用；返回值同时携带 Gateway 可用性（ONLINE/STALE/OFFLINE），
// 由调用方（Planner）负责新鲜度语义：STALE/OFFLINE 不得做自治决策。

package agent.tool

import agent.adapter.*
import agent.contract.*

/// get_state 工具：读取设备快照（设备状态 + Gateway 可用性）。
public class GetStateTool <: AgentTool {
    private let adapter: DeviceAdapter

    public init(adapter: DeviceAdapter) {
        this.adapter = adapter
    }

    public func name(): String {
        return "get_state"
    }

    public func descriptor(): ToolDescriptor {
        return ToolDescriptor(
            "get_state",
            "device_id: String",
            "DeviceSnapshot { device: DeviceState, gateway: { availability, last_state_age_ms } }",
            RiskLevel.ReadOnly,
            "快照即证据本身；新鲜度由 gateway.availability 判定，不自行推断"
        )
    }

    /// 读取快照。设备不存在时抛 ContractError。
    public func get(deviceId: String): DeviceSnapshot {
        return adapter.getState(deviceId)
    }
}
