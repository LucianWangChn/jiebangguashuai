# 当前状态

> 更新日期：2026-08-24。状态只描述当前证据支持的范围。

## 已完成

- Device Contract v0.1-rc1 与 JSON Schema 已固定在 `book/contracts/`。
- WS63 `v0.2.2` 已完成 PIR、光敏、RGB、OLED 驱动、本地 AUTO/REMOTE、Wi-Fi 和 IoTDA MQTT 集成。
- 实板已连续验证启动、NTP、MQTT、属性上报、命令响应、设备影子、PIR x 明暗四状态，以及 Gateway 的 `REMOTE -> ON -> OFF -> AUTO` 和 presence 双向策略闭环。
- 构建、Memory 检查、烧录确认、双 RESET、实时串口监督和云端验收流程已固化；COM3 于 2026-08-23 只读复核为现有 `room_node_01`，属于受保护基线，不能分配给任何尚未完成实体绑定的新设备。
- Agent 的契约模型、MockDeviceAdapter、Planner、Tool、FailureRouter、Memory 与三类场景测试已迁入 `agent/`。
- Agent `RealGatewayAdapter` 已使用 Cangjie stdx HTTP/SSE 实现正式 Gateway 映射；支持 Bearer Header、严格 localhost URL、代理绕过与目标端口校验、错误状态保守映射、SSE 心跳/分片/重连校准、并发与回调自退订及随机会话 `request_id`。`--real-command` 会在 Planner 前通过 `/health` 强制确认 `control_owner=agent`，否则不发送命令 POST；正式 Gateway 也会在 POST 边界重新检查控制权，非 Agent 模式在 executor 前返回 409 并关闭连接。
- Agent 提供 `--real-state`、`--real-events`、`--real-command` 显式入口和 `agent/run.ps1` stdx 运行包装器；Planner → Tool → stdx HTTP → localhost 假 Gateway → 回读的软件闭环已完成，未连接正式 Gateway 或实体设备。
- Gateway 已实现 IoTDA 双 Topic、RC1 Schema 校验、状态新鲜度、持久幂等、标准命令 ACK/影子回读和 localhost HTTP/SSE Agent API。
- Gateway 已实现 `control_owner=presence_policy|agent`：Agent 模式不切 REMOTE、不运行 presence 策略，也不自行发灯控命令。
- Gateway 停机软件安全链已覆盖：先关闭命令接纳、拒绝 partial-body、排空已接纳命令；HTTP 清理异常仍排空；等待 presence worker 确定退出后再恢复 AUTO；启动异常事务回滚；AUTO 未确认或关键清理失败时非零退出并保留 status/evidence。
- IoTDA `smarthome` 已精确对齐为 `power/presence` 与 `set_light/set_control_mode`；课程遗留模型字段已清理，路由规则 `jbg_device_contract_v1` 已激活。
- Engineering Harness 已建立 Device Manifest、Capability/Interface/Environment Registry、EngineeringTask/Result/Memory Schema、项目 Rule、6 个项目 Skill、结构化 Engineering Memory、Validator 与 Doctor；仓库内项目资产已通过软件校验。CodeArts CLI `26.8.8` 已实际加载项目 Rule/Skill，并完成不含具体未来设备目标的只读 Harness/Memory 验收；认证仅在本机受控进程中临时注入，当前进程没有持久认证状态。
- Harness 已提供通用 `CREATE_DEVICE` 与 `EVOLVE_DEVICE` 模板及纯内存语义自测。仓库不预置下一台设备的名称、能力、硬件、接口、拓扑或云映射；这些信息只在用户向 CodeArts 提交具体任务后由 Gap Analysis 发现并生成草案。
- `cloud.device.registration` 与 `gateway.device.mapping` 已完成 R1/R2/R3：`iotda.py` 新增 `list_devices/create_device/update_device/delete_device`；`cloud.py` 新增 `ensure_device_registration`（inventory → diff → apply → readback），创建设备 payload 使用 IoTDA `node_id/device_name/auth_info` 语义且设备 secret 仅从环境注入；`cli.py` 新增 `register-device` action，`run.ps1` 新增 `RegisterDevice` 映射，`config.py` 新增 `device_name` 与外部 `device_secret` 字段。69 项 Gateway 软件测试通过（E1）。R3 云端 readback 确认 `device_id=6a7a8f667f2e6c302f8e069d_SmartLight_01`、`device_name=SmartLight_01`、`product_id=6a7a8f667f2e6c302f8e069d` 对齐（E3）。

## 部分完成

- Agent RealGatewayAdapter 目前证据为 localhost fixture 的 E1 软件验证；尚未执行 Agent → 正式 Python Gateway → IoTDA → WS63 的真实命令与事件 E2E。
- 正式运行时拓扑已固定为 `OpenHarmony ↔ Agent ↔ Gateway ↔ IoTDA/设备`；但 Agent 当前只有命令行入口，尚未实现供 OpenHarmony 使用的请求、授权、任务状态和事件服务边界。
- Gateway 新增的停机异常路径只有确定性软件测试；尚未在实体设备上执行断网、超时、进程中断和恢复失败注入。
- Harmony 当前只有 ArkTS 主页面源码，缺少完整工程元数据、构建验证与真机证据；页面仍需迁移到尚未冻结的 OpenHarmony—Agent 服务契约，正式产品路径不得直接依赖 Gateway URL、SSE 或凭据。
- OLED 驱动返回 `oled=ready`，但页面仍需人工目视确认。
- 30 分钟稳定性与实体影像证据尚待补充。

## 未完成

- OpenHarmony → Agent → 正式 Python Gateway → IoTDA → 现有 WS63 → 回读 → Agent → OpenHarmony 的实体 E2E；
- OpenHarmony—Agent 服务契约、Agent 服务入口、Harmony 工程补齐、正式接口迁移与真机展示；
- 实板故障降级与恢复注入；
- 下一项设备工程任务尚未指定；其身份、能力、硬件接口、拓扑、固件 profile、云映射及验收范围必须在收到用户任务后再发现和建模。

## 当前工程门

1. 保持 `room_node_01 / COM3 / v0.2.2` 黄金基线不变，不复位、不烧录、不下发正式命令。
2. 当前没有预置的新设备任务。用户向 CodeArts 提交具体设备目标后，Harness 才分类为 `CREATE_DEVICE` 或 `EVOLVE_DEVICE`，随后建立 Context、Gap、Impact、Plan 和草案；不从历史聊天或示例推断目标设备。
3. Agent 实体链验证必须以 Gateway `control_owner=agent` 启动，并在单独授权后执行；结束时确认 AUTO 恢复。
4. 后续任何云端写操作需要新的 R3 授权；每次烧录、复位或实体刺激需要绑定确切资产与固件身份的新 R4 授权。
5. 正式产品主链路只能是 `OpenHarmony ↔ Agent ↔ Gateway ↔ IoTDA/设备`；人工只读诊断可以直接访问 Gateway，但不得作为 E5 或正式界面实现。

固件身份、端云证据和复盘见 [`../hardware/ws63/NOTES.md`](../hardware/ws63/NOTES.md)。
