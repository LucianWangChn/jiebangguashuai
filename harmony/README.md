# Harmony / OpenHarmony Product Agent Client

本目录现在是可独立执行 ArkTS 类型检查并生成 unsigned HAP 的 Stage 工程。正式产品边界固定为：

```text
Harmony / OpenHarmony 应用 ↔ Product Agent ↔ Gateway ↔ IoTDA/设备
```

应用只调用 Product Agent HTTP MVP：

- `POST /api/v1/requests`
- `POST /api/v1/authorizations`
- `GET /api/v1/tasks?request_id=...`
- `GET /api/v1/snapshot?device_id=...`

页面不会配置或调用 Gateway、IoTDA、MQTT，也不会构造设备 Command JSON。MVP 不使用事件长连接；任务恢复和状态更新均通过轮询完成。

远端 Agent 可以保留显式启用的 relay 作为开发者诊断兼容，但正式页面不发现、不配置、
也不调用该 relay。诊断 relay 不能替代 Product Agent 的请求、授权、任务和快照四接口，
其结果也不能作为产品页面或实体闭环证据。

AUTO/REMOTE 模式按钮提交 Product Agent 已注册的精确自然语言意图 `将灯光控制模式切换为 AUTO|REMOTE`，随后仍走授权、Task 与回读流程。Harmony 不解析该意图为底层动作，也不拼接设备 Command。

页面另提供自由文本「对话 / 指令」输入卡片：任意自然语言经同一四接口提交（如「开灯」「屋里有点暗」「灯开了吗」「不要开灯」），实体动作仍需授权确认，否定句/歧义表达由 Product Agent 如实返回 `NEEDS_INPUT`，疑问句只读快照，页面不做本地意图解析。

页面采用按钮导航：首页只有状态栏、两个功能入口按钮（「对话」点击进入对话界面；「环境」点击查看环境状态）和灯光控制卡片；对话界面负责自由文本输入与事件日志，环境状态界面负责有人/无人、环境亮暗与温湿度只读展示。窗口宽度 ≥ 600vp（平板/横屏）时环境状态界面的传感器与温湿度卡片双列并排，手机竖屏保持单列；断点由 `@ohos.mediaquery` 动态监听，旋转窗口即时切换。

## 平板语音（小星）

对话界面底部另有「语音（小星）」卡片。链路固定为：

```text
本地唤醒（当前为显式手动唤醒；native KWS 桥待集成）
  → 平板采集 16 kHz / 16-bit / 单声道 PCM
  → 局域网 WebSocket → 现场电脑 voice.relay → 华为 SIS 流式 ASR
  → 最终文本 → submitVoiceText() → AgentClient.submitRequest()
  → 既有 Product Agent 请求 / 授权 / 任务 / 回读链路
```

实现位于 `entry/src/main/ets/voice/`：

| 文件 | 职责 |
|---|---|
| `VoiceController.ets` | 状态机（IDLE / LISTENING_WAKEWORD / AWAKE / LISTENING_COMMAND / RECOGNIZING / DISPATCHING / ERROR）与四个可替换接口 |
| `VoiceDeployment.ets` | relay 地址 / 局域网令牌 / 超时 / 手动唤醒开关，全部来自受控部署注入；环回地址、缺失配置、过短令牌一律 fail closed |
| `MicrophonePermission.ets` | 运行时申请 `ohos.permission.MICROPHONE`，拒绝即不可用 |
| `MicrophoneSource.ets` | `AudioCapturer` 采集 40 ms 帧（16 kHz 单声道 S16LE） |
| `RelayAsrClient.ets` | relay WebSocket 客户端：`{"type":"start"}` → PCM → `{"type":"end"}`，解析 `asr_result{text,final}`；令牌不写日志 |
| `MicrophoneCommandRecognizer.ets` | 配置 → 权限 → 连接 → 采集上传 → 最终文本的顺序编排，失败即释放资源 |
| `WakeWordDetectors.ets` | `ManualWakeWordDetector`（显式手动）与 `UnavailableKwsWakeWordDetector`（原生桥缺失时 fail closed） |

部署注入（与 Product Agent 同机制，源码无默认值）：

```text
jbg.voice.relayUrl              例：ws://192.168.x.x:8795（不得是 127.0.0.1/localhost）
jbg.voice.relayToken            与 relay 的 VOICE_RELAY_TOKEN 一致，≥24 字符
jbg.voice.commandTimeoutSeconds 可选，5–30，默认 15
jbg.voice.manualWakeEnabled     可选，默认 true
```

**能力边界（不得越界宣称）**：语音卡片、麦克风授权、PCM 采集、relay 客户端、文本入口接线与静态边界测试
均已实现并通过 ArkTS 类型检查与 unsigned HAP 构建（E1）。**未验证项**：平板真机麦克风采集、唤醒词
“小星小星”（native KWS 未构建）、平板 → 电脑 Wi-Fi relay、真实 ASR 文本与端到端时延。
因此当前现场只能使用「手动唤醒」，且必须如实说明这一点。

最近一次构建证据（2026-09-15，`OHOS_BASE_SDK_HOME` 指向 OpenHarmony SDK API 23 的 ASCII 副本构建）：
`BUILD SUCCESSFUL`，产物 `entry-default-unsigned.hap`（479,812 B），sha256
`24751d49c4f844985cb0285752c7fbb42c6246b2df853aad2c980b451178a45b`；日志与产物副本在
`.local/harmony-build/voice-20260915-214152/`（Git 忽略）。静态边界测试：
`python -B -m unittest discover -s .\harmony\tests` → 25 项通过。

细节见 [`docs/VOICE_MODEL_SETUP.md`](docs/VOICE_MODEL_SETUP.md)（模型放置/打包与验收顺序）与
[`docs/TABLET_VOICE_RUNBOOK.md`](docs/TABLET_VOICE_RUNBOOK.md)（现场部署与排障手册）。

## 本机构建

在仓库根目录运行：

```powershell
.\harmony\build.ps1 -Clean
```

构建脚本会发现本机 DevEco Studio，显式使用其 bundled Node、JBR、Hvigor 与 SDK，不依赖 PATH 中的系统 Node/Java。当前机器最后一次验证使用：

- DevEco Studio `6.1.1`
- Hvigor `6.24.4`
- HarmonyOS SDK `6.1.1.125 / API 24`
- `TYPE CHECK SUCCESSFUL`
- `BUILD SUCCESSFUL`
- 产物 `harmony/entry/build/default/outputs/default/entry-default-unsigned.hap`

脚本同时使用 DevEco bundled `ohpm` 按 `oh-package-lock.json5` 执行 `install --all`，
避免依赖版本随机器缓存漂移。可通过 `DEVECO_STUDIO_HOME` 或兼容的 `DEVECO_HOME`
显式指定 DevEco 根目录；脚本结束时会恢复调用者原有的 SDK、JBR、Node 与 PATH 环境。
如果 Hvigor 对包含非 ASCII 字符的工程路径报告 `00306003 Specification Limit Violation`，
应在纯 ASCII 路径的受控副本中执行同一构建，并保留该次源码与产物证据。

`build.ps1` 会在每次运行结束时输出该次 HAP 的实际 SHA-256。该哈希只标识同一次
构建中被保存的具体 artifact；HAP 容器包含打包元数据，当前没有可复现构建证明，
因此历史 SHA 不应被当作源码版本或跨构建 golden hash。需要验收可复现性时，必须保留
两份实际 HAP 并逐条目比较内容与 ZIP 元数据；缺少双 artifact 时结论应为
`REPRODUCIBILITY_NOT_PROVEN`。

本机安装的是 DevEco bundled HarmonyOS SDK，因此这份结果证明当前 ArkTS 源码和 HAP 工程可由该工具链编译；它不证明任意 OpenHarmony 发行版或目标设备版本都兼容。目标设备 SDK/API 确认后仍需重新构建和安装验证。

当前仓库内不带签名配置，`build.ps1` 的产物是 unsigned HAP。该结果是 E1 软件构建证据，不证明签名、安装、真机网络、Product Agent 互操作或实体闭环。

平板要求 HAP 带签名块，未签名 HAP 会被 `bm install` 以 `9568320 no signature file` 拒绝。仓库外的 `.local/`（Git-ignored）现已有一套可复现的本地签名流程，材料全部来自本机 OpenHarmony SDK 自带工具链：
`hap-sign-tool.jar` + `OpenHarmony.p12`（SDK 默认测试口令）→ 用 *OpenHarmony Application CA* 私钥签发新的应用证书链 → 用 SDK 的 `UnsgnedReleasedProfileTemplate.json` 生成本 bundle 的 release profile 并签名 → `sign-app` 产出可安装 HAP。驱动脚本为 `.local/tmp/make_oh_signing.ps1`（一次性派生身份）与 `.local/tmp/build_and_sign.ps1`（镜像源码 → 构建 → 签 profile → 签 HAP）。签名身份、profile 与口令只存在于 `.local/`，不进仓库、日志或截图。

该流程把证据从 E1（仅构建）推进到 E2（构建 + 签名 + 产物哈希），但**安装、启动、真机麦克风、relay 链路与实体闭环仍为 `NOT_RUN`**，除非有对应的设备实测证据。部署方式（局域网直连 vs `hdc rport` 反向隧道）与现场排障见 [`docs/TABLET_VOICE_RUNBOOK.md`](docs/TABLET_VOICE_RUNBOOK.md)。

## 部署配置

`EntryAbility` 只接受受控启动 `Want.parameters` 中的以下键，并在页面加载前注入 `AppStorage`：

```text
jbg.productAgent.baseUrl
jbg.productAgent.apiToken
jbg.productAgent.principal
jbg.productAgent.lightingDeviceId
jbg.productAgent.environmentDeviceId
```

其中 `baseUrl` 与 `apiToken` 没有源码默认值；缺失时页面 fail closed 并显示部署配置错误。Token 必须由受控部署配置或安全存储在运行时注入，不得写入仓库、日志或截图。这里的 Token 是 Product Agent API Token，不是 Gateway Token。

真机不能把电脑上的 Product Agent 当作设备自身的环回服务。部署地址必须是设备可达的 Agent 地址。`module.json5` 已声明 `ohos.permission.INTERNET`；仓库没有为方便调试而全局放开明文流量，正式演示应使用 HTTPS，或在明确目标环境后增加最小范围的网络安全配置。

## 快照分流

- `profile=lighting` 必须同时为 `schema_version=0.1-rc1`；
- `profile=environment` 必须同时为 `schema_version=0.2-env-draft1`；
- 环境节点当前只读，温度范围为 `-40..125 °C`，湿度范围为 `0..100 %RH`；
- Product Agent 拒绝陈旧快照时，页面不会把旧值当作当前事实。

## 不确定 POST 与幂等恢复

- 明确 HTTP 4xx 视为 Product Agent 确定拒绝；
- HTTP 5xx、超时、网络错误或成功响应解析失败，都不能证明 POST 未到达；
- 上述不确定情况只查询原 `request_id`，不会创建替代 ID；
- 页面把活动任务的 `request_id + device_id` 作为同一身份绑定持久化；
- 授权结果不确定且 Task 仍为 `PENDING_AUTHORIZATION` 时，只允许幂等重试上一次决定。

## 边界测试

```powershell
python -B -m unittest discover -s .\harmony\tests -v
```

静态测试与 HAP 构建共同证明源码、工程元数据、请求形状、部署注入边界和环境 Schema 分流达到 E1。没有执行的签名、安装、真机和实体项目仍必须报告 `NOT_RUN`。
