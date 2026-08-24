// device_adapter.cj —— DeviceAdapter 接口（agent.adapter 包）
//
// 对应 Device Contract v0.1-rc1：
//   - 第 15 节（Agent Tool 接口）：get_state / set_light / set_control_mode / subscribe_events；
//   - 第 17 节（Mock Device Adapter 要求）。
//
// 上层（Agent Tool / Gateway 模拟）只依赖该接口，不关心底层链路
// （MQTT / IoTDA / 串口 / NearLink / 进程内 Mock）。
//
// 推送通道说明（冻结映射）：
//   - Gateway 内部使用 DeviceState 心跳计算可用性；
//   - Agent 的 subscribe_events 只接收规范化 DeviceEvent；
//   - 当前事实始终由 getState() 返回的 DeviceSnapshot 提供。

package agent.adapter

import agent.contract.*

/// DeviceAdapter：对上层隐藏具体设备链路的适配器接口。
/// 订阅回调类型为 (DeviceEvent) -> Unit。
public interface DeviceAdapter {
    /// 按 payload.schema_version 分流并返回异构快照。
    func getProfileState(deviceId: String): ProfileDeviceSnapshot

    /// 获取设备快照（设备状态 + Gateway 可用性）。设备不存在时抛异常。
    /// 该兼容入口只接受灯光 profile。
    func getState(deviceId: String): DeviceSnapshot

    /// 只读环境 profile。非环境节点时抛异常。
    func getEnvState(deviceId: String): EnvDeviceSnapshot

    /// 实体命令前的 Gateway 控制权准入。Mock 可无操作；正式 Adapter 必须 fail closed。
    func requireCommandAdmission(): Unit

    /// 设置灯输出状态；requestId 为幂等键（契约 9.2 / 14.1）。
    /// AUTO 模式返回 FAILED/MODE_CONFLICT；REMOTE 模式直接执行。
    func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult

    /// 切换控制模式；requestId 为幂等键。
    func setControlMode(deviceId: String, mode: ControlMode, requestId: String): ToolExecutionResult

    /// 订阅设备事件。事件只负责唤醒 Agent；处理时应重新调用 getState() 校准事实。
    /// 重复订阅会替换回调。
    func subscribeEvents(deviceId: String, callback: (DeviceEvent) -> Unit): Unit

    /// 取消订阅。
    func unsubscribeEvents(deviceId: String): Unit
}
