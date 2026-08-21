// device_adapter.cj —— DeviceAdapter 接口（agent.adapter 包）
//
// 对应 Device Contract v0.1-rc1：
//   - 第 15 节（Agent Tool 接口）：get_state / set_light / set_control_mode / subscribe_events；
//   - 第 17 节（Mock Device Adapter 要求）。
//
// 上层（Agent Tool / Gateway 模拟）只依赖该接口，不关心底层链路
// （MQTT / IoTDA / 串口 / NearLink / 进程内 Mock）。
//
// 推送通道说明（契约第 5/6/7 节）：
//   - 状态变化立即上报 + 每 5 秒心跳 → DeviceState 消息（Gateway 据此计算可用性）；
//   - 变化语义 → DeviceEvent 消息（motion_changed / brightness_changed /
//     light_reported_changed / control_mode_changed）。
//   因此订阅回调收到 AdapterMessage（State | Event）联合。

package agent.adapter

import agent.contract.*

/// 设备推送消息：DeviceState（状态上报 / 心跳）或 DeviceEvent（规范化事件）。
public enum AdapterMessage {
    | State(DeviceState)
    | Event(DeviceEvent)
}

/// DeviceAdapter：对上层隐藏具体设备链路的适配器接口。
/// 订阅回调类型为 (AdapterMessage) -> Unit。
public interface DeviceAdapter {
    /// 获取设备快照（设备状态 + Gateway 可用性）。设备不存在时抛异常。
    func getState(deviceId: String): DeviceSnapshot

    /// 设置灯输出状态；requestId 为幂等键（契约 9.2 / 14.1）。
    /// AUTO 模式返回 FAILED/MODE_CONFLICT；REMOTE 模式直接执行。
    func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult

    /// 切换控制模式；requestId 为幂等键。
    func setControlMode(deviceId: String, mode: ControlMode, requestId: String): ToolExecutionResult

    /// 订阅设备推送（状态 + 事件）。重复订阅会替换回调。
    func subscribeEvents(deviceId: String, callback: (AdapterMessage) -> Unit): Unit

    /// 取消订阅。
    func unsubscribeEvents(deviceId: String): Unit
}
