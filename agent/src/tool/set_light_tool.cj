// set_light_tool.cj —— set_light Tool（agent.tool 包）
//
// 契约 15.2：set_light(device_id, power, request_id?) -> ToolExecutionResult。
// Tool 层职责（契约 15.2 原文）：
//   生成/维护 request_id；发送 command；等待 command_result；5 秒超时；幂等重试；
//   返回 SUCCESS / FAILED / UNKNOWN。
// 本实现中 request_id 由 Planner 提供（重试必须复用原 request_id，见 FailureRouter），
// 超时/幂等/UNKNOWN 语义由下层 Adapter（MockDeviceAdapter）实现。
// 注意：SUCCESS 只代表「参数/模式检查通过、软件输出状态已设置」，
//       不代表实体灯已被独立确认（契约 12/22）。

package agent.tool

import agent.adapter.*
import agent.contract.*

/// set_light 工具：请求把灯输出状态设为 power（仅 REMOTE 模式可执行）。
public class SetLightTool <: AgentTool {
    private let adapter: DeviceAdapter

    public init(adapter: DeviceAdapter) {
        this.adapter = adapter
    }

    public func name(): String {
        return "set_light"
    }

    public func descriptor(): ToolDescriptor {
        return ToolDescriptor(
            "set_light",
            "device_id: String, power: ON|OFF, request_id: String(幂等键)",
            "ToolExecutionResult { SUCCESS | FAILED(MODE_CONFLICT/... ) | UNKNOWN(RESULT_TIMEOUT) }",
            RiskLevel.Medium,
            "执行后 get_state 回读 reported.power == 目标（软件层 E1，非实体证据）"
        )
    }

    /// 发送 set_light 命令。requestId 必须非空（幂等键，契约 9.2 / 14.1）。
    public func set(deviceId: String, power: Power, requestId: String): ToolExecutionResult {
        return adapter.setLight(deviceId, power, requestId)
    }
}
