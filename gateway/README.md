# Gateway

本模块把真实 WS63、Huawei IoTDA 与 Agent 的 Device Contract 隔离开。它不包含凭据，不依赖串口，也不会执行编译、烧录或复位。

> 主实现为 Python（`iot_gateway/`，`run.ps1` 入口，真实 IoTDA 实板验证）；
> 另保留 Node.js 模拟参考（`gateway.js` + `internal/*.js`），用于无硬件/无云端时的软件层闭环验证（见「模拟参考」一节）。

## 已实现边界

```text
WS63 properties/report -> IoTDA -> sensor_data MQTTS
WS63 messages/up       -> IoTDA -> device_contract MQTTS
Gateway decision       -> IoTDA v5 standard command -> WS63
WS63 command response  -> IoTDA REST response
WS63 properties/report -> IoTDA shadow readback
Agent                  -> localhost:8787 Device Contract API
```

- `sensor_data` 用于低延迟获取 `power/presence`。
- `device_contract` 转发固件原始 `state/event/command_result`，Gateway 使用仓库 JSON Schema 校验，不伪造 `boot_id/seq/is_bright/control_mode`。
- `control_owner=presence_policy`（默认兼容模式）时，presence 策略是 `true -> ON`、`false -> OFF`；它只表示 PIR 当前触发，不解释为持续占用。Gateway 启动前切换 `REMOTE`。
- `control_owner=agent` 时，Serve 不切换 `REMOTE`、不启动 presence worker，也不会自行发出灯控命令；控制模式和灯控完全由 Agent 的显式 Tool 调用决定。
- 两种控制权模式正常停止时都恢复 `AUTO`，避免 Gateway/Agent 退出后设备失去本地自治；`presence_policy` 只恢复它接管的主灯光路由，`agent` 模式逐一恢复全部 `command_enabled=true` 的灯光路由，任一路由未确认都会让停机失败并保留分设备结果。`agent` 模式禁止与 CLI 的 `--no-restore-auto` 同用，运行时也会强制执行安全恢复。
- 停机先关闭 Agent 命令接纳，拒绝尚未上传完整的 POST，排空已接纳命令；即使 HTTP socket 清理异常也继续排空。随后停止订阅并等待 presence worker 确定退出，最后才请求 `AUTO`。启动中断同样事务性回滚。
- `AUTO` 返回 `FAILED/UNKNOWN`、恢复调用异常或关键清理失败都会让 Serve 非零退出，并把结果写入本地 status/evidence；不会把“已尝试恢复”写成“已确认恢复”。这些异常路径目前只有 E1 软件测试，尚未做实体故障注入。
- `set_light` 只有收到设备 ACK 且影子回读一致才返回 Tool `SUCCESS`；无法确认返回 `UNKNOWN`，不猜测结果。
- 首次由 presence 引起的成功灯控会生成 `.local/gateway/evidence/presence-roundtrip.json`，可在无人盯终端时完成实物触发留证。
- MQTTS 瞬态断线会累计 `error_count`；自动重连后清除当前 `last_error` 并保留 `last_error_at/last_recovered_at`，区分当前故障与历史故障。

## 配置

复制非敏感模板到 Git 忽略目录并填写设备映射：

```powershell
Copy-Item .\gateway\config.example.json .\.local\gateway\config.json
```

`devices[]` 是正式路由集合；每项显式绑定
`logical_device_id + cloud_device_id + schema_version + MQTT topic`。当前支持灯光
`0.1-rc1` 与环境读数 `0.2-env-draft1`。桥接节点还必须填写
`bridge_via_logical_device_id`，且其 `cloud_device_id` 必须与桥接源一致；仅让两个
payload 共享同一个云 envelope 不会自动获得归属。环境读数 profile 固定只读，不能配置
`command_enabled=true`，也不消费 `power/presence` 属性 Topic。

旧版单个 `device` 对象仍会自动转换为一项主灯光路由，原有配置无需立即迁移。多路由下，
旧的 `cloud_device_id/logical_device_id/product_id/service_id` 访问仍指向
`primary=true` 的主路由，供现有 Cloud、Verify 与安全恢复流程兼容使用。

IAM 密码、应用侧 Access Key / Access Code 只能通过环境变量或 `-CredentialDir` 注入。`tools/run_with_huawei_env.py` 只把值传给子进程，不打印也不写盘。

控制权可在配置的 `runtime.control_owner` 中设置为 `presence_policy` 或 `agent`，也可由环境变量 `GATEWAY_CONTROL_OWNER` 或 Serve 参数覆盖。优先级为 Serve 参数、环境变量、配置文件、默认值 `presence_policy`；非法值会直接拒绝启动。

## 标准流程

```powershell
# 1. 只读检查
pwsh -File .\gateway\run.ps1 -Action Doctor -CredentialDir <华为云凭据目录>

# 2. 预览并应用精确物模型与 device.message 转发规则
pwsh -File .\gateway\run.ps1 -Action PlanCloud -CredentialDir <华为云凭据目录>
pwsh -File .\gateway\run.ps1 -Action ApplyCloud -CredentialDir <华为云凭据目录>

# 3. 真实命令、ACK、影子回读验证；末尾恢复 AUTO
pwsh -File .\gateway\run.ps1 -Action Verify -CredentialDir <华为云凭据目录>

# 4a. 默认兼容模式：Gateway presence 策略拥有控制权
pwsh -File .\gateway\run.ps1 -Action Serve -CredentialDir <华为云凭据目录>

# 4b. Agent 拥有控制权：Serve 不自动切 REMOTE，也不运行 presence 策略
pwsh -File .\gateway\run.ps1 -Action Serve -ControlOwner agent `
  -CredentialDir <华为云凭据目录>

# 两种模式正常停止都会恢复 AUTO
pwsh -File .\gateway\run.ps1 -Action Status
pwsh -File .\gateway\run.ps1 -Action Stop
```

后台运行可追加 `-Background`。脚本只有在 MQTT 与运行态真正就绪后才返回；`Status` 同时报告 PID、状态快照和日志路径。`Stop` 最多等待 90 秒并核对 AUTO 恢复；超时只报告仍在安全排空，不会强杀进程。状态、日志、命令账本和实测证据只写入 `.local/gateway/`。

`cloud/smarthome-capabilities.json` 将 `smarthome` 标记为本项目独占的精确模型。`ApplyCloud` 会从该服务删除不在清单中的课程遗留属性、命令和命令参数；不要把这一模式用于多人共用的产品服务。产品 ID 与现有设备不变，物模型对齐不要求固件重烧录。

## Agent API

```text
GET  /health
GET  /v1/devices/{logical_device_id}/state
GET  /v1/devices/{logical_device_id}/events  (SSE)
POST /v1/commands
GET  /v1/service-records?service_id={id}&principal={principal}
POST /v1/service-records
```

`GET /health` 返回 `ok=true` 和 `gateway.control_owner` 等运行状态。Agent 的命令入口只在该字段明确为 `agent` 时放行；默认 `presence_policy`、字段缺失或健康检查失败都不得发送命令 POST。健康预检不是授权替代：正式 API 会在每个 `POST /v1/commands` 上再次检查运行时控制权。非 `agent` 模式在读取请求体和进入 command admission/executor 前返回 HTTP 409、标记 `Connection: close`，且不调用云端命令执行器。

`POST /v1/commands` 请求体是完整 Device Contract `Command`，返回
`ToolExecutionResult`。`state` 与 SSE 事件按 logical device 的显式路由选择 Schema：
灯光使用 `device-contract.schema.json`，环境读数使用
`env-sensing-contract.schema.json`。命令只允许发往声明了 `command_enabled=true`
的灯光路由；只读环境节点在进入 executor 前返回 400。

事件订阅请求必须携带 `Accept: text/event-stream`。SSE 只推送设备真实上报的完整 `DeviceEvent`，不把周期 `DeviceState` 或状态心跳伪装成事件：

```text
id: {boot_id}:{seq}
event: {DeviceEvent.name}
data: {完整 DeviceEvent JSON}
```

每个 SSE 客户端使用独立的有界非阻塞队列；MQTT 回调只入队，不直接写 socket。Gateway 会发送 SSE 注释心跳，并在客户端断开后安全退订。事件不做永久保存，Agent 重连后必须重新调用 `get_state` 校准当前事实。

默认只绑定 `127.0.0.1`；设置 `GATEWAY_API_TOKEN` 后，所有正式接口均要求 `Authorization: Bearer <token>`。Agent 对应关系及可复制的仓颉声明见 [`../book/contracts/AGENT_GATEWAY_MAPPING.md`](../book/contracts/AGENT_GATEWAY_MAPPING.md)。

### Agent 持久记录技术接口

Serve 显式注入 `ServiceRecordStore`，默认数据库为 ignored
`.local/gateway/service-tasks.sqlite3`。单独构造 `GatewayApiServer` 时不自动启用存储，
测试须显式传入临时数据库。存储接口只允许 loopback Gateway，且必须配置非空
`GATEWAY_API_TOKEN`；存储未注入或 Token 未配置时返回 503，其他既有接口行为不变。

该接口仅供仓颉 Agent 保存 opaque 业务快照及事件/动作收据；`principal` 由受认证的内部
Agent 断言，Gateway 不对用户进行业务授权、生成计划、解释快照或执行动作。
平板/手表继续只调用 Product Agent，不能直接访问本接口。

```json
{
  "service_id": "tasks:owner-1",
  "principal": "owner-1",
  "expected_version": 0,
  "snapshot": {"tasks": []},
  "events": [{"event_id": "event-1", "type": "opaque-agent-event"}],
  "actions": [{"action_id": "action-1", "type": "opaque-agent-receipt"}]
}
```

顶层字段必须精确匹配上述六项。`snapshot` 为 JSON 对象，`events/actions` 为对象数组，
可以为空；非空项必须分别包含 `event_id/action_id`。查询须使用 URL 编码，
`service_id/principal` 各出现一次。所有 ID 限 1–128 个 ASCII 字符，允许字母、数字及
`._:@/-`，首字符须为字母或数字。快照上限 64 KiB；每次每类收据最多 64 项，单项
8 KiB；JSON 深度最多 32，单对象树最多 4096 个值，HTTP 请求体最多 2 MiB。

GET 与成功 POST 均返回 `{service_id, principal, version, snapshot}`。新建使用
`expected_version=0`，成功后版本加一。SQLite `BEGIN IMMEDIATE` 事务将版本比较、
快照、事件、动作原子提交；`service_id` 全局绑定一个 principal，事件/动作 ID 在
同一 service 内唯一。版本过期、重放或重复收据均返回 409，任何失败都不留下部分快照
或收据；调用方必须重新读取并由 Agent 决定如何处理，不能盲目重放外部动作。
跨 principal 读取/改写与记录不存在均返回 404，不暴露别人的快照。

机器错误码为 `SERVICE_RECORD_INVALID`（400）、`SERVICE_RECORD_NOT_FOUND`（404）、
`SERVICE_RECORD_CONFLICT`（409）、`SERVICE_STORE_UNAVAILABLE`（503）；Token 错误仍为
401。停止时拒绝尚未接纳的存储写入，并排空已接纳事务。持久收据不代表设备动作已执行，
也不改变下节原有设备命令的幂等和 UNKNOWN 语义。

新增的重启恢复、双连接 CAS、跨 principal、重复收据、事务中途故障回滚与 HTTP 边界测试
均为 E1 软件验证；不构成车、表、云或实体行为验证。

## 幂等限制

Gateway 按 Agent `request_id + command + args` 持久去重，并拒绝冲突。IoTDA 标准命令 API 不允许调用方指定设备 Topic 中的 `request_id`，因此网络超时后不能以同一设备 request ID 重发。此时 Gateway 返回并缓存 `UNKNOWN`，再通过影子或后续状态确认，避免盲目重复执行。

## 测试

```powershell
# Python 主实现（契约解析、状态新鲜度、幂等、MQTT 假连接等）
python -m pip install -r .\gateway\requirements.txt
$env:PYTHONPATH = ".\gateway"
python -m unittest discover -s .\gateway\tests -v
```

### 模拟参考（Node.js，无硬件/无云端）

`gateway.js` + `internal/*.js` 提供 Device Contract 严格模型与模拟 WS63 数据源，用于软件层闭环验证：

```powershell
node .\gateway\tests\run.js              # 契约层 13 项 + 模拟最小闭环 8 项：共 21 项
node .\gateway\tests\integration.test.js # 产品级集成：21 项业务断言 + 终态/退出码守卫
```

证据（模拟层，仅 E1，非实体闭环）见 [`tests/evidence/roundtrip-e2e.txt`](tests/evidence/roundtrip-e2e.txt)
与 [`tests/evidence/integration.txt`](tests/evidence/integration.txt)。

## 目录

```text
gateway/
├─ run.ps1            主实现入口（Python，真实 IoTDA）
├─ iot_gateway/       Python 实现包（api/cloud/command/config/contract/iotda/mqtt/runtime/state）
├─ requirements.txt   Python 依赖（paho-mqtt、jsonschema）
├─ config.example.json  非敏感配置模板（真实配置放 .local/gateway/）
├─ cloud/smarthome-capabilities.json  IoTDA 物模型精确清单
├─ DESIGN.md          传输边界设计
├─ README.md          本文件
├─ gateway.js         Node 模拟参考入口（离线软件层验证）
├─ internal/          Node 模拟参考实现（contract/simulated_source/command_ledger/decision/http_server）
├─ tests/
│  ├─ test_*.py       Python 主实现单元测试（unittest）
│  ├─ run.js / contract.test.js / roundtrip.test.js / integration.test.js / harness.js  Node 模拟参考测试
│  └─ evidence/       模拟层验证证据（纯文本，无凭据）
└─ ../tools/run_with_huawei_env.py  华为云凭据注入（位于仓库根 tools/）
```

## 配置与凭据边界

- 运行配置与真实 IoTDA 凭据只放 `.local/gateway/`（`.local/gateway/config.json`、`.local/gateway/evidence/`），**不提交**；
- IAM 密码、Access Key / Access Code 仅经环境变量或 `-CredentialDir` 注入，`tools/run_with_huawei_env.py` 只透传不落盘；
- 无硬件/无云端时可用 Node 模拟参考复现软件层闭环；它不替代 Python 主实现的实板证据。
