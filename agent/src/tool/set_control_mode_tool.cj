// set_control_mode_tool.cj —— set_control_mode Tool（agent.tool 包）
//
// 契约 15.3：set_control_mode(device_id, mode, request_id?) -> ToolExecutionResult。
// 模式语义（契约 8.3）：
//   AUTO→REMOTE：保留当时的 reported.power；REMOTE→AUTO：立即按传感器重算灯。
// 本工具是 set_light 的前置条件工具：AUTO 下 set_light 会被设备拒绝（MODE_CONFLICT），
// 因此 Planner 在需要执行灯控制前先确保 REMOTE。

package agent.tool

import agent.adapter.*
import agent.contract.*

/// set_control_mode 工具：切换控制模式（AUTO / REMOTE）。
public class SetControlModeTool <: AgentTool {
    private let adapter: DeviceAdapter

    public init(adapter: DeviceAdapter) {
        this.adapter = adapter
    }

    public func name(): String {
        return "set_control_mode"
    }

    public func descriptor(): ToolDescriptor {
        return ToolDescriptor(
            "set_control_mode",
            "device_id: String, mode: AUTO|REMOTE, request_id: String(幂等键)",
            "ToolExecutionResult { SUCCESS | FAILED | UNKNOWN(RESULT_TIMEOUT) }",
            RiskLevel.Medium,
            "执行后 get_state 回读 control_mode == 目标；回读失败或 UNKNOWN 不得推断成功"
        )
    }

    /// 发送 set_control_mode 命令。requestId 必须非空（幂等键）。
    public func set(deviceId: String, mode: ControlMode, requestId: String): ToolExecutionResult {
        return adapter.setControlMode(deviceId, mode, requestId)
    }
}
