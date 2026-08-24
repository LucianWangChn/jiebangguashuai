# 当前状态

> 更新日期：2026-08-24。状态只描述当前证据支持的范围。

## 已完成

- 华为云凭据已配置到 `.local/cred/`（外部注入，不入库、不提交），并通过只读 `Doctor` 验证：IAM token、IoTDA 设备查询与影子回读均成功；`SmartLight_01` 的 cloud_device_id / product_id 映射与云端返回一致；正式 Gateway 所需配置已生成于 `.local/gateway/config.json`。
- 正式 Gateway 应用侧 MQTT 双 Topic（`sensor_data` / `device_contract`）只读订阅验证通过（`listen` 25s：broker 连接与订阅建立成功；设备离线期间 0 消息）。
- 全量软件回归于 2026-08-24 新鲜重验通过：Engineering Harness 23/23、Gateway Python 单测 56/56、Node 参考 21+21、Agent RealGatewayAdapter 49/49 与 Planner→HTTP fixture 闭环、ws63 无硬件回归 6/6（confirmation/pnp 需 UTF-8 正确解析环境，pwsh 7 语义）、Agent HTTP API 10/10（health/snapshot/REMOTE→ON 命令/幂等重放/SSE+心跳/501/device_id 400/代理绕过）与默认 8080 就绪、`project_doctor` 全绿。
- Device Contract v0.1-rc1 与 JSON Schema 已固定在 `book/contracts/`。
- WS63 `v0.2.2` 已完成 PIR、光敏、RGB、OLED 驱动、本地 AUTO/REMOTE、Wi-Fi 和 IoTDA MQTT 集成。
- 实板已连续验证启动、NTP、MQTT、属性上报、命令响应、设备影子、PIR x 明暗四状态，以及 Gateway 的 `REMOTE -> ON -> OFF -> AUTO` 和 presence 双向策略闭环。
- 构建、Memory 检查、烧录确认、双 RESET、实时串口监督和云端验收流程已固化；COM3 于 2026-08-23 只读复核为现有 `room_node_01`，属于受保护基线，不能分配给任何尚未完成实体绑定的新设备。
- Agent 的契约模型、MockDeviceAdapter、Planner、Tool、FailureRouter、Memory 与三类场景测试已迁入 `agent/`。
- Agent `RealGatewayAdapter` 已使用 Cangjie stdx HTTP/SSE 实现正式 Gateway 映射；支持 Bearer Header、严格 localhost URL、代理绕过与目标端口校验、错误状态保守映射、SSE 心跳/分片/重连校准、并发与回调自退订及随机会话 `request_id`。`--real-command` 会在 Planner 前通过 `/health` 强制确认 `control_owner=agent`，否则不发送命令 POST；正式 Gateway 也会在 POST 边界重新检查控制权，非 Agent 模式在 executor 前返回 409 并关闭连接。
- Agent 提供 `--real-state`、`--real-events`、`--real-command` 显式入口和 `agent/run.ps1` stdx 运行包装器；Planner → Tool → stdx HTTP → localhost 假 Gateway → 回读的软件闭环已完成，未连接正式 Gateway 或实体设备。
- Agent HTTP API（`agent/src/api/agent_http_server.cj`）已实现：默认绑定 `127.0.0.1:8080`，通过 `RealGatewayAdapter` 中转正式 Gateway；提供 `/health`、`/api/v1/devices/{id}/snapshot`、`/api/v1/devices/{id}/commands`、`/api/v1/devices/{id}/events`（SSE）与 `/api/v1/autonomy/confirm`（正式自治链未建立时 501）。已通过 localhost fixture 冒烟验证（health/snapshot/REMOTE 命令/SSE 事件转发/501），入口为 `agent.exe --serve`（`agent/run.ps1 --serve`）。
- Harmony 已补齐 Stage 模型工程骨架（`AppScope`、`module.json5`、`EntryAbility`、资源、路由表、`harmony/build.ps1` 一键构建脚本），页面改为连接 Agent HTTP API（路径 `/api/v1/...`、事件改 SSE、保留 3 秒轮询兜底），不再直接依赖 Gateway 传输细节。
- Gateway 已实现 IoTDA 双 Topic、RC1 Schema 校验、状态新鲜度、持久幂等、标准命令 ACK/影子回读和 localhost HTTP/SSE Agent API。
- Gateway 已实现 `control_owner=presence_policy|agent`：Agent 模式不切 REMOTE、不运行 presence 策略，也不自行发灯控命令。
- Gateway 停机软件安全链已覆盖：先关闭命令接纳、拒绝 partial-body、排空已接纳命令；HTTP 清理异常仍排空；等待 presence worker 确定退出后再恢复 AUTO；启动异常事务回滚；AUTO 未确认或关键清理失败时非零退出并保留 status/evidence。
- IoTDA `smarthome` 已精确对齐为 `power/presence` 与 `set_light/set_control_mode`；课程遗留模型字段已清理，路由规则 `jbg_device_contract_v1` 已激活。
- Engineering Harness 已建立 Device Manifest、Capability/Interface/Environment Registry、EngineeringTask/Result/Memory Schema、项目 Rule、6 个项目 Skill、结构化 Engineering Memory、Validator 与 Doctor；仓库内项目资产已通过软件校验，外部 CodeArts Doer 客户端版本与实际加载状态仍为 `UNKNOWN`。
- Harness 已提供通用 `CREATE_DEVICE` 与 `EVOLVE_DEVICE` 模板及纯内存语义自测。仓库不预置下一台设备的名称、能力、硬件、接口、拓扑或云映射；这些信息只在用户向 CodeArts 提交具体任务后由 Gap Analysis 发现并生成草案。

## 部分完成

- Agent RealGatewayAdapter 目前证据为 localhost fixture 的 E1 软件验证；尚未执行 Agent → 正式 Python Gateway → IoTDA → WS63 的真实命令与事件 E2E。Agent HTTP API 同样只有 localhost fixture 的 E1 验证。
- 正式 Gateway `Serve` 运行时实例尚未启动：其停止路径会尝试恢复 AUTO（命令调用边界），且设备离线时无数据可读；待硬件上电且授权后进行。
- Harmony 工程骨架与页面已接入 Agent HTTP API，并已在 ASCII 副本路径（`C:\Users\Kealy\Desktop\jbg-harmony-build`）通过 ArkTS 编译与 HAP 打包（debug 未签名）；原仓库路径含中文「揭榜挂帅」触发 hvigor `00306003` 限制，需 ASCII 副本构建；真机安装与展示证据待补。
- Gateway 新增的停机异常路径只有确定性软件测试；尚未在实体设备上执行断网、超时、进程中断和恢复失败注入。
- OLED 驱动返回 `oled=ready`，但页面仍需人工目视确认。
- 30 分钟稳定性与实体影像证据尚待补充。

## 未完成

- Agent、正式 Python Gateway、IoTDA 和现有 WS63 的实体 E2E（Agent HTTP API 同样未接正式 Gateway 与实体板）；
- Harmony 工程在 DevEco 环境的构建验证与真机展示（骨架与页面已就绪，HAP 已在 ASCII 副本构建成功；真机安装/展示待补）；
- 实板故障降级与恢复注入；
- 设备 `SmartLight_01` 当前 `OFFLINE`（硬件不在手边，未上电联网）；实体数据流（上报/命令/事件）待板上电后验证；
- 下一项设备工程任务尚未指定；其身份、能力、硬件接口、拓扑、固件 profile、云映射及验收范围必须在收到用户任务后再发现和建模。

## 当前工程门

1. 保持 `room_node_01 / COM3 / v0.2.2` 黄金基线不变，不复位、不烧录、不下发正式命令。
2. 当前没有预置的新设备任务。用户向 CodeArts 提交具体设备目标后，Harness 才分类为 `CREATE_DEVICE` 或 `EVOLVE_DEVICE`，随后建立 Context、Gap、Impact、Plan 和草案；不从历史聊天或示例推断目标设备。
3. Agent 实体链验证必须以 Gateway `control_owner=agent` 启动，并在单独授权后执行；结束时确认 AUTO 恢复。
4. 后续任何云端写操作需要新的 R3 授权；每次烧录、复位或实体刺激需要绑定确切资产与固件身份的新 R4 授权。
5. 华为云凭据仅存于 `.local/cred/` 与 `.local/gateway/config.json`（gitignored），不回显、不提交；本机 Python 验证建议使用 Store Python 3.13（win-amd64），PyPI 拉取需清华镜像 + `--trusted-host`；仓库脚本按 pwsh 7 语义编写，Windows PowerShell 5.1 会误解析 UTF-8 无 BOM 脚本。

固件身份、端云证据和复盘见 [`../hardware/ws63/NOTES.md`](../hardware/ws63/NOTES.md)。
