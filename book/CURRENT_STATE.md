# 当前状态

> 更新日期：2026-08-21。状态只描述当前证据支持的范围。

## 已完成

- Device Contract v0.1-rc1 与 JSON Schema 已固定在 `book/contracts/`。
- WS63 `v0.2.2` 已完成 PIR、光敏、RGB、OLED 驱动、本地 AUTO/REMOTE、Wi-Fi 和 IoTDA MQTT 集成。
- 实板已连续验证启动、NTP、MQTT、属性上报、命令响应、设备影子以及 PIR x 明暗四状态。
- 构建、Memory 检查、烧录确认、双 RESET、实时串口监督和云端验收流程已固化。
- Agent 的契约模型、MockDeviceAdapter、Planner、Tool、FailureRouter、Memory 与三场景测试已迁入 `agent/`。

## 部分完成

- Gateway 已完成传输边界设计（`gateway/DESIGN.md`）与模拟源最小闭环：Device Contract 模型、REST+WS API（对齐 Harmony 页面冻结接口）、request_id 台账与超时→UNKNOWN、本地决策（提议→授权→执行→回读）均已在模拟层验证（`gateway/tests/` 单元 22 项 + 产品级集成 22 项全通过，证据见 `gateway/tests/evidence/`）；真实 IoTDA 源与 Agent RealGatewayAdapter 尚未实现。
- Agent 当前只连接 MockDeviceAdapter，尚未连接真实 Gateway。
- Harmony 当前只有 ArkTS 主页面源码，缺少完整工程元数据、构建验证与真机证据；页面已修正契约偏差（set_control_mode 返回格式、UNKNOWN 回读确认、demo 事件订阅），未经 DevEco 构建验证。
- OLED 驱动返回 `oled=ready`，但页面仍需人工目视确认。
- 30 分钟稳定性与实体影像证据尚待补充。

## 未完成

- Gateway 真实 IoTDA 源：动态密码（timestamp 为 HMAC key、device secret 为 message）、`power⇄brightness` 物模型映射、真实 MQTT 通道双向闭环；
- Agent `RealGatewayAdapter` 接入真实 Gateway（Planner/Tool/Memory 零改动）；
- 人体状态上报触发云端决策、灯控命令和状态回读的真实 E5 闭环；
- Agent、Gateway、Harmony 的跨层联调；
- 实板故障降级与恢复。

## 当前任务

1. 实现 Gateway 真实 IoTDA 源：动态密码鉴权、`power⇄brightness` 物模型映射、真实 MQTT 订阅与命令下发（设计已冻结于 `gateway/DESIGN.md`）。
2. 实现 Agent `RealGatewayAdapter`（实现 `DeviceAdapter` 接口），接入真实 Gateway。
3. 在不复位、不烧录当前设备的条件下验证 Gateway 真实在线闭环。
4. 接入 Agent，再补齐 Harmony 工程与真机展示。

固件身份、端云证据和复盘见 [`../hardware/ws63/NOTES.md`](../hardware/ws63/NOTES.md)。
