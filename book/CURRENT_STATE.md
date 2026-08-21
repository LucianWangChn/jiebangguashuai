# 当前状态

> 更新日期：2026-08-21。状态只描述当前证据支持的范围。

## 已完成

- Device Contract v0.1-rc1 与 JSON Schema 已固定在 `book/contracts/`。
- WS63 `v0.2.2` 已完成 PIR、光敏、RGB、OLED 驱动、本地 AUTO/REMOTE、Wi-Fi 和 IoTDA MQTT 集成。
- 实板已连续验证启动、NTP、MQTT、属性上报、命令响应、设备影子以及 PIR x 明暗四状态。
- 构建、Memory 检查、烧录确认、双 RESET、实时串口监督和云端验收流程已固化。
- Agent 的契约模型、MockDeviceAdapter、Planner、Tool、FailureRouter、Memory 与三场景测试已迁入 `agent/`。
- Gateway 已实现 IoTDA 双 Topic、RC1 Schema 校验、状态新鲜度、持久幂等、标准命令 ACK/影子回读、本机 HTTP/SSE Agent API 和停止时恢复 AUTO；SSE 只推送真实 `DeviceEvent`，支持鉴权、独立有界队列、心跳与断开清理。
- IoTDA `smarthome` 已精确对齐为 `power/presence` 与 `set_light/set_control_mode`；课程遗留模型字段已清理，路由规则 `jbg_device_contract_v1` 已激活。
- 真实设备已通过 `REMOTE -> ON -> OFF -> AUTO` 和 Agent API 命令重放闭环，设备保持 ONLINE。
- presence 策略已完成实板纠偏闭环：真实状态上报 `presence=false,power=ON` 后，Gateway 下发 OFF，设备 ACK、完整 state 与影子回读均为 OFF，并自动生成验收证据。
- 修复版固件已烧录并捕获新 `boot_id=boot-56c8660a81d71904`；新启动周期的 `set_control_mode SUCCESS` 正确回报 `reported.control_mode`，Gateway 契约违规数为 0。
- 真实 PIR 已完成 `presence=true -> ON` 与 `presence=false -> OFF` 双向策略闭环，并最终恢复 AUTO。

## 部分完成

- Node.js 模拟参考已完成 Device Contract、REST/WS、request_id 台账、UNKNOWN 和本地决策的离线闭环；Python 主实现已接入真实 IoTDA 与实板。尚未完成的是 Agent `RealGatewayAdapter`。
- Agent 当前只连接 MockDeviceAdapter，尚未连接真实 Gateway。
- Harmony 当前只有 ArkTS 主页面源码，缺少完整工程元数据、构建验证与真机证据；页面已修正契约偏差（set_control_mode 返回格式、UNKNOWN 回读确认、demo 事件订阅），未经 DevEco 构建验证。
- OLED 驱动返回 `oled=ready`，但页面仍需人工目视确认。
- 30 分钟稳定性与实体影像证据尚待补充。

## 未完成

- Agent `RealGatewayAdapter` 接入真实 Gateway（localhost:8787 Device Contract API，Planner/Tool/Memory 零改动）；
- Agent、Gateway、Harmony 的跨层联调；
- 实板故障降级与恢复；
- Harmony 工程补齐与真机展示（见下）。

## 当前任务

1. 将 Agent 的真实 Adapter 接到 `localhost:8787` Device Contract API。
2. 补齐 Harmony 工程与真机展示。
3. 补充 30 分钟稳定性、OLED 目视和实体影像证据。
4. 后续任何再次烧录仍需重新展示固件身份并取得新的明确确认。

固件身份、端云证据和复盘见 [`../hardware/ws63/NOTES.md`](../hardware/ws63/NOTES.md)。
