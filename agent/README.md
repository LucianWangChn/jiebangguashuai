# Agent 运行说明

## 本机工具链与持久服务

本机路径写在 ignored `.local/toolchain.json`，空值形状见
`engineering/tools/toolchain.example.json`。SDK和stdx保留在仓库外；使用
`pwsh -File engineering/tools/agent-env.ps1 -Action Doctor|Build|Tests|Run`
在受控进程中注入路径，退出恢复环境。当前工程需要仓颉1.0.0与stdx1.0.0.1。
含空格/中文路径可显式配置一个指向当前仓库的ASCII junction，包装器会核对目标，不能指向别的工作区。

新增持久服务接口为 `POST/GET /api/v1/services` 和
`POST /api/v1/service-actions`，详见
[`service-task-contract.md`](../book/contracts/service-task-contract.md)。
用运行时 `JBG_AGENT_CLIENTS_JSON` 给平板和手机各分配独立Token并绑定同一principal；
它们不继承旧Token权限。Gateway正式Serve为服务提供SQLite CAS存储，不能用旧无存储fixture
假装验证持久化。单Agent实例、确认后执行、执行前持久栅栏和UNKNOWN不重发是首版边界。

原四接口的TaskStore保持进程内兼容；新服务才支持跨进程恢复。本轮软件CLI跨端验证
不是原生HAP、Wear Engine或实车验证。`tools/service_client.py --help`提供软件客户端用法。

本目录包含仓颉 Agent 的契约模型、Mock 设备、Planner/Tool/Memory 运行链、连接 Gateway 的 `RealGatewayAdapter`，以及供 OpenHarmony 使用的 Product Agent HTTP 服务。

## 构建与测试

```powershell
powershell -ExecutionPolicy Bypass -File .\agent\build.ps1 -Tests
```

构建依赖仓颉 1.0.0 和 stdx 1.0.0.1。`build.ps1` 优先读取 `CANGJIE_STDX_PATH`，也会尝试发现工作区旁的 CangjieMagic stdx 包；它会校验并链接 HTTP、TLS、URL、日志和密码学依赖。stdx DLL 只在运行构建产物期间临时加入 `PATH`，不会复制进仓库。

`-Tests` 会启动仅绑定随机 localhost 端口的假 Gateway，验证 Bearer Header、GET、碎片 SSE、并发退订、跨进程 request_id、异常 HTTP 状态，以及完整的 Planner → Tool → stdx HTTP → 状态回读链。它还会启动正式 Cangjie `--serve` 入口做 localhost 黑盒测试，独立核对错误 Agent Token、未授权/拒绝动作、主体不匹配、原始 Gateway Command、重复/冲突 request_id、UNKNOWN 和异构快照边界。测试不连接正式 Gateway、串口、云端或实体设备。

## 运行入口

无参数保持原有 Mock 自检和三类场景：

```powershell
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1
```

真实 Gateway 入口：

```powershell
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --real-state [device_id]
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --real-events [device_id]
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --real-command 开灯 [device_id]
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --real-command 关灯 [device_id]
```

Product Agent 服务入口：

```powershell
$env:JBG_AGENT_API_TOKEN = "<OpenHarmony-to-Agent token>"
$env:GATEWAY_API_TOKEN = "<Agent-to-Gateway token>"
$env:JBG_GATEWAY_BASE_URL = "http://127.0.0.1:8787"
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --serve
```

默认绑定 `127.0.0.1:8790`。可用 `JBG_AGENT_BIND_HOST`、`JBG_AGENT_PORT`，或 `--serve <host> <port>` 覆盖部署地址。两个 Token 必须非空且不同，均只通过环境进入进程。

HTTP MVP 固定为：

- `GET /health`；
- `POST /api/v1/requests`；
- `POST /api/v1/authorizations`；
- `GET /api/v1/tasks?request_id=...`；
- `GET /api/v1/snapshot?device_id=...`。

除 `/health` 外均要求 `Authorization: Bearer <JBG_AGENT_API_TOKEN>`。实体动作先进入 `PENDING_AUTHORIZATION`；授权后才执行 `Planner → Policy → ToolRegistry → RealGatewayAdapter → Gateway → 回读`。相同 `request_id` 与相同内容返回缓存结果，不同内容返回 409；原始 Gateway Command JSON 直接返回 400。当前 TaskStore 为进程内存储，支持服务进程存活期间的重试恢复，尚未提供跨进程持久化。

有副作用的自然语言只接受共享白名单能够精确解析的开灯、关灯和
`将灯光控制模式切换为 AUTO|REMOTE`。否定句（如“不要开灯”）返回
`NEEDS_INPUT`，灯光疑问句（如“灯开了吗”）只读取快照；无法精确解析的
`ExplicitCommand` 会在生成任务图前失败关闭，绝不默认解释为开灯。模式切换使用
`get_state → set_control_mode → verify_control_mode`，同样必须经过授权、Tool 和回读。

诊断 relay 入口（本机兼容调试，默认拒绝启动）：

```powershell
$env:JBG_AGENT_UNSAFE_RELAY_ENABLE = "true"
$env:GATEWAY_API_TOKEN = "<Agent-to-Gateway token>"
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --serve-relay [device_id]
# 可选：$env:JBG_AGENT_API_PORT = "8080"
```

该入口保留远端分支的 Harmony relay 协议，端点与语义见
`book/contracts/AGENT_GATEWAY_MAPPING.md` 第 10 节：
`GET /health`、`GET /api/v1/devices/{id}/snapshot`、`POST /api/v1/devices/{id}/commands`、
`GET /api/v1/devices/{id}/events`（SSE）、`POST /api/v1/autonomy/confirm`（正式自治链
未建立时 501）。事件推送使用 SSE（stdx 无 WebSocket server）。

relay 当前没有请求级 Token 和授权门，因此不是正式产品路径。入口必须显式设置
`JBG_AGENT_UNSAFE_RELAY_ENABLE=true`，强制绑定 `127.0.0.1`，并在启动前检查
`GATEWAY_API_TOKEN` 和 `runtime.control_owner=agent`；`0.0.0.0`、局域网地址及其他主机名
一律拒绝。OpenHarmony 正式请求必须使用上面的 `--serve` 四接口，经 Token、任务和独立授权后执行。

`run.ps1` 会发现外部 stdx，并只在 Agent 子进程运行期间把其目录放到 `PATH` 最前，
避免系统中其他同名 DLL 抢先加载。不要绕过包装器直接运行 `agent.exe`。

`--real-state` 和 `--real-events` 只执行 localhost GET；事件模式可用 `Ctrl+C` 停止。`--real-command` 不绕过运行时，而是执行既有的 Planner、Tool、FailureRouter 和 Memory 链，最后输出 `FINAL_OUTCOME` 与 `FINAL_STATE`。

`--real-command` 会先保留并输出 Planner 的 `FINAL_OUTCOME`。若随后额外获取最终状态时发生瞬态失败，则输出 `FINAL_STATE=UNKNOWN` 和 `FINAL_WARNING`，并以非零状态退出；不会把已经形成的 Planner 结果覆盖成笼统异常。

使用真实命令前，正式 Gateway 的 `runtime.control_owner` 必须明确配置为 `agent`。`--real-command` 会在 Planner 启动前先读取 `GET /health`，且只有响应同时满足 `ok=true` 和 `gateway.control_owner="agent"` 才继续。字段缺失、类型非法、`presence_policy`、非 200 或网络异常都会保守拒绝，且不会发送 `POST /v1/commands`。正式 Gateway 还会在每个命令 POST 的服务端边界重新检查当前控制权；非 `agent` 模式会在读取请求体、进入 command admission 或调用执行器前返回 HTTP 409 并关闭连接，防止预检后的状态变化或其他客户端绕过。`--real-state` 与 `--real-events` 是只读入口，不受此命令准入检查影响。

## 环境变量与安全边界

- `JBG_GATEWAY_BASE_URL`：默认 `http://127.0.0.1:8787`；只接受 `http://127.0.0.1[:port]` 或 `http://localhost[:port]`。
- `JBG_DEVICE_ID`：默认 `room_node_01`。Bootstrap 优先读取 `physical_devices[].logical_device_id`，不会把资产编号当作 Gateway 路由 ID。
- `GATEWAY_API_TOKEN`：仅在内存中作为 Bearer Header 发送，不写文件、不进入命令行参数。
- `JBG_AGENT_API_TOKEN`：OpenHarmony 调 Product Agent 的独立 Bearer Token；不得与 `GATEWAY_API_TOKEN` 相同。
- `JBG_AGENT_BIND_HOST` / `JBG_AGENT_PORT`：Product Agent 服务部署地址，默认 `127.0.0.1:8790`。
- `JBG_AGENT_UNSAFE_RELAY_ENABLE`：仅用于启用未带请求授权的本机诊断 relay；默认关闭，只有精确值 `true` 生效。
- `JBG_AGENT_API_ADDR` / `JBG_AGENT_API_PORT`：诊断 relay 地址/端口；地址只接受 `127.0.0.1`，端口默认 `8080`。

POST 已尝试发送后的传输异常、HTTP 5xx、非法响应或 `request_id` 错配一律返回 `UNKNOWN / RESULT_TIMEOUT`，不得推断命令成功或失败。上层保留原 `request_id`，并通过 `getState()` 回读 `reported` 状态确认；仍无法确认时显式保留不确定性。

SSE 只向上层交付 `DeviceEvent`。每次重连成功后必须先通过 `getState()` 校准；校准失败时丢弃该连接上的事件并继续有界退避重连。

本轮只执行了 Mock、离线测试和 localhost 假 Gateway 命令，未对正式 Gateway、COM3、云端或实体开发板下发命令。
