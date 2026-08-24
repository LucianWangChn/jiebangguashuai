// get_profile_state_tool.cj —— Product Agent 的异构快照读取入口。

package agent.tool

import agent.adapter.*
import agent.contract.*

public class GetProfileStateTool <: AgentTool {
    private let adapter: DeviceAdapter

    public init(adapter: DeviceAdapter) {
        this.adapter = adapter
    }

    public func name(): String {
        return "get_profile_state"
    }

    public func descriptor(): ToolDescriptor {
        return ToolDescriptor(
            "get_profile_state",
            "device_id: String",
            "ProfileDeviceSnapshot { lighting | environment }",
            RiskLevel.ReadOnly,
            "Gateway Schema Router 校验后返回；Agent 再检查 availability"
        )
    }

    public func get(deviceId: String): ProfileDeviceSnapshot {
        return adapter.getProfileState(deviceId)
    }
}
