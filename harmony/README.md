# Harmony Agent 控制台

OpenHarmony（ArkTS）人机交互页面，连接 Agent HTTP API（`agent/src/api/agent_http_server.cj`，
默认 `127.0.0.1:8080`），由 Agent 中转正式 Gateway 与 IoTDA/WS63。页面不直接依赖
Gateway 的 `/v1` 传输细节。

## 工程结构（Stage 模型）

```text
harmony/
├─ build.ps1                一键构建（在 DevEco 环境运行，见下）
├─ build-profile.json5      工程级构建配置（API 24 / debug+release）
├─ hvigorfile.ts            hvigor 工程入口
├─ oh-package.json5         工程依赖声明
├─ hvigor/hvigor-config.json5
├─ AppScope/                应用级配置（bundleName、图标）
└─ entry/
   ├─ build-profile.json5   entry 模块构建配置
   ├─ hvigorfile.ts
   ├─ oh-package.json5
   └─ src/main/
      ├─ module.json5       模块声明 + INTERNET 权限
      ├─ ets/entryability/EntryAbility.ets
      ├─ ets/pages/index.ets  主页面（AgentClient：snapshot / commands / SSE 事件）
      └─ resources/         字符串、颜色、图标、路由表
```

## 与 Agent HTTP API 的接口

| 方法 | 路径 | 语义 |
|---|---|---|
| GET | `/health` | Agent API 状态 + 上游可达性 |
| GET | `/api/v1/devices/{id}/snapshot` | `DeviceSnapshot` JSON |
| POST | `/api/v1/devices/{id}/commands` | Command JSON → `ToolExecutionResult` |
| GET | `/api/v1/devices/{id}/events` | SSE：`DeviceEvent` 推送 |
| POST | `/api/v1/autonomy/confirm` | 正式自治链未建立 → 501（页面如实提示） |

事件推送使用 SSE（stdx 无 WebSocket server）；页面保留 3 秒轮询兜底，
不会把命令受理当作实体执行证据。详细映射见
[`book/contracts/AGENT_GATEWAY_MAPPING.md`](../book/contracts/AGENT_GATEWAY_MAPPING.md)。

## 构建（在 DevEco 环境运行）

本目录的 `build.ps1` 需要 DevEco Studio 6.1.1 + OpenHarmony SDK API 24 +
hvigor 6.24.4（本机已检测到）。**注意**：hvigor/ohpm 会把缓存写入用户主目录
（`~/.hvigor`、`~/.ohpm`、npm cache），在 DSH 沙箱内会被拒绝，所以请在
普通 PowerShell 中运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\harmony\build.ps1
```

产物：`entry\build\default\outputs\default\entry-default-*.hap`。

真机调试要点：

- 真机不能访问电脑的 `127.0.0.1`。启动 Agent HTTP API 时把绑定地址设为局域网地址：
  `$env:JBG_AGENT_API_ADDR = "0.0.0.0"`（或指定 IP），并在 `index.ets` 的
  `AGENT_API_BASE` 填电脑的局域网 IP。
- 开发期使用明文 HTTP 需要网络安全配置（`cleartextTrafficPermitted=true`）
  或在 DevEco 的 `module.json5`/网络配置中允许。

## 状态

`book/project.json` 标为 `SOURCE_PARTIAL`：页面与工程骨架已就绪，但本机
DevEco 命令行构建受沙箱写主目录限制未在本会话内跑通，真机展示证据待补。
