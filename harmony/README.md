# Harmony / OpenHarmony Product Agent Client

本目录现在是可独立执行 ArkTS 类型检查并生成 unsigned HAP 的 Stage 工程。正式产品边界固定为：

```text
Harmony / OpenHarmony 应用 ↔ Product Agent ↔ Gateway ↔ IoTDA/设备
```

原有设备控制继续调用 Product Agent HTTP MVP：

- `POST /api/v1/requests`
- `POST /api/v1/authorizations`
- `GET /api/v1/tasks?request_id=...`
- `GET /api/v1/snapshot?device_id=...`

新增服务任务入口使用独立 `serviceToken`，消费 `POST/GET /api/v1/services` 和
`POST /api/v1/service-actions`。它支持创建单步已注册灯控计划、按服务ID查询，以及明确确认、
拒绝和窗口内执行；其他客户端可接续同一持久服务。契约见
[`service-task-contract.md`](../book/contracts/service-task-contract.md)。未注入serviceToken时仅禁用此面板。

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

构建脚本会发现本机 DevEco Studio，显式使用其 bundled Node、JBR、Hvigor 与 SDK，不依赖 PATH 中的系统 Node/Java。以下是原机器的历史构建证据，不能代表新机器已具备这些外部依赖：

- DevEco Studio `6.1.1`
- Hvigor `6.24.4`
- HarmonyOS SDK `6.1.1.125 / API 24`
- `TYPE CHECK SUCCESSFUL`
- `BUILD SUCCESSFUL`
- 历史产物 `harmony/entry/build/default/outputs/default/entry-default-unsigned.hap`

脚本同时使用 DevEco bundled `ohpm` 按 `oh-package-lock.json5` 执行 `install --all`，
避免依赖版本随机器缓存漂移。可通过 `DEVECO_STUDIO_HOME` 或兼容的 `DEVECO_HOME`
显式指定 DevEco 根目录；显式路径无效时直接拒绝，不回退到另一份安装。未显式指定时才查询 Windows 安装登记与 Program Files 常规目录，不再包含原机器盘符或用户名路径。
SDK 按 `OHOS_BASE_SDK_HOME`、`DEVECO_SDK_HOME`、当前用户 `LOCALAPPDATA/OpenHarmony/Sdk`、DevEco bundled SDK 的顺序选择；显式 SDK 路径无效即拒绝。脚本结束时恢复调用者原有的 SDK、JBR、Node 与 PATH 环境。

每次构建先复制无缓存源码到唯一 `.local/harmony-build/<run-id>/`，不再修改工作树的签名元数据、HAR 或模型文件。产物路径以当次 `HARMONY_BUILD_SUCCESS` 输出为准。
若 Hvigor 拒绝含非 ASCII 字符的路径，可把环境变量 `XINGSPACE_HARMONY_BUILD_ROOT` 指向仓库外的纯 ASCII 构建根目录；脚本在其下创建唯一目录，不复用或删除已有目录。外部根目录仍须按本机私有构建产物管理。

原生语音依赖不会随 clone 迁移：提供已核验的 `sherpa_onnx 1.13.3` HAR 至 `.local/tmp/sherpa_onnx.har`，并按 `docs/VOICE_MODEL_SETUP.md` 准备 `.local/models/` 下模型。脚本也接受已由操作者放入被忽略的 `entry/libs/` 和 `rawfile/kws/` 的文件；缺任一输入即拒绝，不静默删去语音功能。仓库不下载或伪造这些外部依赖。

`build.ps1` 会在每次运行结束时输出该次 HAP 的实际 SHA-256。该哈希只标识同一次
构建中被保存的具体 artifact；HAP 容器包含打包元数据，当前没有可复现构建证明，
因此历史 SHA 不应被当作源码版本或跨构建 golden hash。需要验收可复现性时，必须保留
两份实际 HAP 并逐条目比较内容与 ZIP 元数据；缺少双 artifact 时结论应为
`REPRODUCIBILITY_NOT_PROVEN`。

本机安装的是 DevEco bundled HarmonyOS SDK，因此这份结果证明当前 ArkTS 源码和 HAP 工程可由该工具链编译；它不证明任意 OpenHarmony 发行版或目标设备版本都兼容。目标设备 SDK/API 确认后仍需重新构建和安装验证。

当前仓库内不带签名配置，`build.ps1` 的产物是 unsigned HAP。该结果是 E1 软件构建证据，不证明签名、安装、真机网络、Product Agent 互操作或实体闭环。

平板安装要求有效签名。现在的 `build-profile.json5` 不保存证书、profile、密钥库、别名或口令，也不引用任何签名身份；默认仅构建 unsigned HAP。

如需使用操作者新配置的本机签名身份，先将 `signing-config.example.json` 复制到被忽略的 `.local/harmony-signing/material.json`，按 DevEco 当前工具链要求填入 material 字段。证书、profile、密钥库只能位于 `.local/` 或仓库外；相对路径以该 JSON 所在目录为基准。示例中的空值不能直接使用，不从原电脑、历史日志或旧口令恢复身份。

```powershell
.\harmony\build.ps1 -Clean -SigningConfig .\.local\harmony-signing\material.json
```

脚本严格校验字段和文件存在性，仅把签名配置覆盖到该次被忽略的构建副本，源 `build-profile.json5` 保持 unsigned；不输出 material 内容或口令。构建副本含私有签名路径与材料字段，须与 `.local/` 一样保留在本机。`local-signing-configured` 只表示向 Hvigor 提供了材料，不代表目标设备接受签名；签名或安装本身也不提升为硬件 E2 证据。

**2026-10-21 本轮验证**：Harmony 离线边界及可执行 staging/签名配置测试 40 项通过；`build.ps1 -Clean` 在 DevEco 发现门退出，尚未执行 ArkTS 类型检查或 HAP 构建。新机器缺少可发现的 DevEco 安装，SDK/HAR/模型仍须逐项准备。签名、安装、真机网络与语音均为 `NOT_RUN`，不沿用原机器历史成功结论。

## 部署配置

`EntryAbility` 只接受受控启动 `Want.parameters` 中的以下键，并在页面加载前注入 `AppStorage`：

```text
jbg.productAgent.baseUrl
jbg.productAgent.apiToken
jbg.productAgent.principal
jbg.productAgent.lightingDeviceId
jbg.productAgent.environmentDeviceId
```

这五项现在全部必填，没有源码默认地址、主体、设备 ID 或 token；缺失时页面 fail closed 并显示部署配置错误。`deployment.example.json` 是空值模板，须复制到 `.local/` 后由受控启动器映射到 `Want.parameters`，应用不会自行读取仓库文件。

新持久任务服务面板另接受可选键 `jbg.productAgent.serviceToken`，同样从受控 Want 注入同名 AppStorage。它是新服务通道的独立凭据，不回退到旧四接口的 `apiToken`，也不会取代旧凭据。缺少该键只禁用新服务面板，原四接口仍按上面五项配置运行；`onNewWant` 未带该键时会清空上一轮 serviceToken，不继承旧服务身份。

冷启动和 `onNewWant` 热启动都完整替换受管理键：缺失、错误类型或空白值会清空旧值；热启动重载页面以重新校验。令牌只留在本次 AppStorage，不写 Preferences，且不迁移历史 `jbg_finals_config`；从图标启动而未注入配置时应显示缺配置。重启恢复服务任务不等于恢复部署凭据，部署层必须重新注入身份。

保留用户显式更改电脑 IPv4/主机名的局域网连接入口，校验后只改变本次 Agent/语音地址（端口分别为 8795/8796），不生成身份或令牌。Token 必须由受控部署配置在运行时注入，不得写入仓库、日志或截图。这里的 Token 是 Product Agent API Token，不是 Gateway Token。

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

服务传输逻辑还可运行真实 `ServiceClient.ets` 转译后的行为测试。用
`XINGSPACE_TEST_NODE` 指定外部Node可执行文件、`XINGSPACE_TEST_TYPESCRIPT` 指定外部
TypeScript模块的 `typescript.js` 后运行上面的unittest命令。缺依赖会明确跳过该项；
此测试覆盖HTTP和部署状态机，不等于ArkTS类型检查、HAP构建或设备网络验证。
