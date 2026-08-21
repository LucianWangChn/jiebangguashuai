# 当前状态

> 更新日期：2026-08-21。状态只描述当前证据支持的范围。

## 已完成

- Device Contract v0.1-rc1 与 JSON Schema 已固定在 `book/contracts/`。
- WS63 `v0.2.2` 已完成 PIR、光敏、RGB、OLED 驱动、本地 AUTO/REMOTE、Wi-Fi 和 IoTDA MQTT 集成。
- 实板已连续验证启动、NTP、MQTT、属性上报、命令响应、设备影子以及 PIR x 明暗四状态。
- 构建、Memory 检查、烧录确认、双 RESET、实时串口监督和云端验收流程已固化。
- Agent 的契约模型、MockDeviceAdapter、Planner、Tool、FailureRouter、Memory 与三场景测试已迁入 `agent/`。
- Gateway 已实现 IoTDA 双 Topic、RC1 Schema 校验、状态新鲜度、持久幂等、标准命令 ACK/影子回读、本机 Agent API 和停止时恢复 AUTO。
- IoTDA `smarthome` 已精确对齐为 `power/presence` 与 `set_light/set_control_mode`；课程遗留模型字段已清理，路由规则 `jbg_device_contract_v1` 已激活。
- 真实设备已通过 `REMOTE -> ON -> OFF -> AUTO` 和 Agent API 命令重放闭环，设备保持 ONLINE。
- presence 策略已完成实板纠偏闭环：真实状态上报 `presence=false,power=ON` 后，Gateway 下发 OFF，设备 ACK、完整 state 与影子回读均为 OFF，并自动生成验收证据。

## 部分完成

- Gateway 已完成传输边界设计（`gateway/DESIGN.md`）与模拟源最小闭环：Device Contract 模型、REST+WS API（对齐 Harmony 页面冻结接口）、request_id 台账与超时→UNKNOWN、本地决策（提议→授权→执行→回读）均已在模拟层验证（`gateway/tests/` 单元 22 项 + 产品级集成 22 项全通过，证据见 `gateway/tests/evidence/`）；真实 IoTDA 源与 Agent RealGatewayAdapter 尚未实现。
- Agent 当前只连接 MockDeviceAdapter，尚未连接真实 Gateway。
- Harmony 当前只有 ArkTS 主页面源码，缺少完整工程元数据、构建验证与真机证据；页面已修正契约偏差（set_control_mode 返回格式、UNKNOWN 回读确认、demo 事件订阅），未经 DevEco 构建验证。
- OLED 驱动返回 `oled=ready`，但页面仍需人工目视确认。
- 30 分钟稳定性与实体影像证据尚待补充。
- 当前板上仍是 `v0.2.2`；仓库已修复 `set_control_mode SUCCESS` 的 `command_result.reported` 编码并编译通过，但按约束没有烧录。
- presence 策略已有 `false -> OFF` 实板证据；Gateway 继续后台运行，尚待人走到 PIR 前补充 `true -> ON` 正向实物证据。

## 未完成

- Agent `RealGatewayAdapter` 接入真实 Gateway（localhost:8787 Device Contract API，Planner/Tool/Memory 零改动）；
- Agent、Gateway、Harmony 的跨层联调；
- 实板故障降级与恢复；
- Harmony 工程补齐与真机展示（见下）。

## 当前任务

1. 保持 Gateway 后台运行，用真实 PIR 触发完成 presence 策略实物留证（`true -> ON` 正向证据）。
2. 将 Agent 的真实 Adapter 接到 `localhost:8787` Device Contract API。
3. 补齐 Harmony 工程与真机展示。
4. 在取得新的烧录确认后，才把 command_result 修复刷入开发板并消除已知契约违规。

固件身份、端云证据和复盘见 [`../hardware/ws63/NOTES.md`](../hardware/ws63/NOTES.md)。
