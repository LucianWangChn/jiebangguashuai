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
      ├─ ets/pages/index.ets  主页面（AgentClient：snapshot / commands / SSE 事件 + 自动重连）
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
SSE 断线按 1s/2s/4s/… 有界退避自动重连，不会把命令受理当作实体执行证据。
详细映射见
[`book/contracts/AGENT_GATEWAY_MAPPING.md`](../book/contracts/AGENT_GATEWAY_MAPPING.md)。

## 构建（在 DevEco 环境运行）

本目录的 `build.ps1` 需要 DevEco Studio 6.1.1 + OpenHarmony SDK API 24 +
hvigor 6.24.4（本机已检测到）。**注意**：

1. **hvigor 拒绝非 ASCII 项目路径**：仓库路径含「揭榜挂帅」，hvigor 报
   `00306003 Specification Limit Violation`。因此必须在 ASCII 路径放一份
   工程副本构建，再同步改动回来（或把仓库移到纯 ASCII 路径）。
2. hvigor/ohpm 会把缓存写入用户主目录（`~/.hvigor`、`~/.ohpm`、npm cache），
   在 DSH 沙箱内会被拒绝，请用普通 PowerShell 运行。

已在本机验证：`ohpm install` → `hvigorw assembleHap`（debug）在 ASCII 副本
路径 `C:\Users\Kealy\Desktop\jbg-harmony-build` 构建成功，产出
`entry\build\default\outputs\default\entry-default-unsigned.hap`（未签名）。

```powershell
# 1. 复制工程到 ASCII 路径（或使用 git 子树/克隆到 ASCII 目录）
# 2. 在副本目录运行
powershell -ExecutionPolicy Bypass -File .\harmony\build.ps1
```

产物：`entry\build\default\outputs\default\entry-default-unsigned.hap`。

真机调试要点：

- 真机不能访问电脑的 `127.0.0.1`。启动 Agent HTTP API 时把绑定地址设为局域网地址：
  `$env:JBG_AGENT_API_ADDR = "0.0.0.0"`（或指定 IP），并在 `index.ets` 的
  `AGENT_API_BASE` 填电脑的局域网 IP。
- 开发期使用明文 HTTP 需要网络安全配置（`cleartextTrafficPermitted=true`）
  或在 DevEco 的 `module.json5`/网络配置中允许。
- 签名：`build-profile.json5` 的 `signingConfigs` 为空，HAP 未签名；真机安装
  需在 DevEco 配置自动签名（登录华为账号）后再构建。

## 状态

`book/project.json` 标为 `SOURCE_PARTIAL`：页面与工程骨架已就绪，HAP 已在
ASCII 副本路径构建成功（ArkTS 编译通过）；原路径中文限制需 ASCII 副本，
真机安装与展示证据待补。