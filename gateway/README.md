# Gateway

本模块把真实 WS63、Huawei IoTDA 与 Agent 的 Device Contract 隔离开。它不包含凭据，不依赖串口，也不会执行编译、烧录或复位。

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
python -m pip install -r .\gateway\requirements.txt
$env:PYTHONPATH = ".\gateway"
python -m unittest discover -s .\gateway\tests -v
```
