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
- presence 策略是 `true -> ON`、`false -> OFF`。它只表示 PIR 当前触发，不解释为持续占用。
- 运行前切换 `REMOTE`；正常停止时先恢复 `AUTO`，避免 Gateway 停止后设备失去本地自治。
- `set_light` 只有收到设备 ACK 且影子回读一致才返回 Tool `SUCCESS`；无法确认返回 `UNKNOWN`，不猜测结果。
- 首次由 presence 引起的成功灯控会生成 `.local/gateway/evidence/presence-roundtrip.json`，可在无人盯终端时完成实物触发留证。
- MQTTS 瞬态断线会累计 `error_count`；自动重连后清除当前 `last_error` 并保留 `last_error_at/last_recovered_at`，区分当前故障与历史故障。

## 配置

复制非敏感模板到 Git 忽略目录并填写设备映射：

```powershell
Copy-Item .\gateway\config.example.json .\.local\gateway\config.json
```

IAM 密码、应用侧 Access Key / Access Code 只能通过环境变量或 `-CredentialDir` 注入。`tools/run_with_huawei_env.py` 只把值传给子进程，不打印也不写盘。

## 标准流程

```powershell
# 1. 只读检查
pwsh -File .\gateway\run.ps1 -Action Doctor -CredentialDir <华为云凭据目录>

# 2. 预览并应用精确物模型与 device.message 转发规则
pwsh -File .\gateway\run.ps1 -Action PlanCloud -CredentialDir <华为云凭据目录>
pwsh -File .\gateway\run.ps1 -Action ApplyCloud -CredentialDir <华为云凭据目录>

# 3. 真实命令、ACK、影子回读验证；末尾恢复 AUTO
pwsh -File .\gateway\run.ps1 -Action Verify -CredentialDir <华为云凭据目录>

# 4. 启动 Gateway；正常停止会恢复 AUTO
pwsh -File .\gateway\run.ps1 -Action Serve -CredentialDir <华为云凭据目录>
pwsh -File .\gateway\run.ps1 -Action Status
pwsh -File .\gateway\run.ps1 -Action Stop
```

后台运行可追加 `-Background`。脚本只有在 MQTT 与运行态真正就绪后才返回；`Status` 同时报告 PID、状态快照和日志路径，`Stop` 等待退出并核对 AUTO 恢复。状态、日志、命令账本和实测证据只写入 `.local/gateway/`。

`cloud/smarthome-capabilities.json` 将 `smarthome` 标记为本项目独占的精确模型。`ApplyCloud` 会从该服务删除不在清单中的课程遗留属性、命令和命令参数；不要把这一模式用于多人共用的产品服务。产品 ID 与现有设备不变，物模型对齐不要求固件重烧录。

## Agent API

```text
GET  /health
GET  /v1/devices/{logical_device_id}/state
POST /v1/commands
```

`POST /v1/commands` 请求体是完整 Device Contract command，返回 `ToolExecutionResult`。默认只绑定 `127.0.0.1`；设置 `GATEWAY_API_TOKEN` 后要求 `Authorization: Bearer <token>`。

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
node .\gateway\tests\run.js              # 契约层 + 模拟最小闭环：22 项断言
node .\gateway\tests\integration.test.js # 产品级集成（模拟页面 HTTP/WS 交互）：22 项断言
```

证据（模拟层，E1/E2，非实体闭环）见 [`tests/evidence/roundtrip-e2e.txt`](tests/evidence/roundtrip-e2e.txt)
与 [`tests/evidence/integration.txt`](tests/evidence/integration.txt)。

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
node .\gateway\tests\run.js              # 契约层 + 模拟最小闭环：22 项断言
node .\gateway\tests\integration.test.js # 产品级集成（模拟页面 HTTP/WS 交互）：22 项断言
```

证据（模拟层，E1/E2，非实体闭环）见 [`tests/evidence/roundtrip-e2e.txt`](tests/evidence/roundtrip-e2e.txt)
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
└─ tools/run_with_huawei_env.py  华为云凭据注入（在仓库根 tools/）
```

## 配置与凭据边界

- 运行配置与真实 IoTDA 凭据只放 `.local/gateway/`（`.local/gateway/config.json`、`.local/gateway/evidence/`），**不提交**；
- IAM 密码、Access Key / Access Code 仅经环境变量或 `-CredentialDir` 注入，`tools/run_with_huawei_env.py` 只透传不落盘；
- 无硬件/无云端时可用 Node 模拟参考复现软件层闭环。
