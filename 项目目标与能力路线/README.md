# 华为 OPC 决赛 Demo：目标、功能、缺口与单机准备清单

> 本文件忠实收敛自共享对话的最终方案，服务于 OPC 决赛现场演示。状态核对日期为 2026-09-15：其中“现有代码”仅指当前本地检出可见内容；对话中曾提及但本检出未找到的文件，均列为待实现/待迁入，不能当成已完成。

## 一句话目标

**“小星”是一套全无线的智慧空间 Agent：平板端本地语音唤醒和识别，真实设备按指令/环境事件工作；它记住用户偏好，在心跳异常时安全降级；同时可现场唤起 CodeArts CLI，调用项目 Skills 对新能力进行工程规划与验证。**

现场由一台电脑、一台平板、两块星闪派组成；平板和两块板以电池/充电宝供电，四台设备间不依赖有线数据连接。电脑承担 Product Agent、Gateway、语义桥和 CodeArts 后台，平板是唯一的人机入口。

## 决赛固定架构

```text
平板：麦克风 → 本地超小 KWS（唤醒词：小星小星）
                         ↓ 唤醒后发送 16 kHz PCM，经 Wi-Fi
电脑：SIS relay → 华为 SIS 流式 ASR → semantic bridge → Product Agent → Gateway → IoTDA → 两块星闪派
                                      ↑                    ↓
                            状态、心跳、事件和验证结果回流

开发闭环：平板语音/文字 → codearts_dev → CodeArts CLI → 项目 Skills → PLAN / VERIFY
```

两块板上的真实外设是灯、光照传感器、温湿度传感器、蜂鸣器和两块 OLED。OLED 可显示“空调”“窗帘”等**虚拟设备状态**以丰富空间叙事，但必须明确其仅为显示模拟，不能冒充实体执行器。

## 必须展示的两个闭环

### 1. 运行闭环：语音、记忆、自治与安全

1. 平板持续运行本地超小 KWS；识别到“小星小星”后才开启 SIS 流式 ASR 会话。未唤醒的音频不上传云端。
2. 文本统一交给 `submitNaturalLanguage(text)`，再经语义桥转为 Product Agent 可处理的自然语言；键盘、语音和 Mock 输入只能共用这一入口，不能另造 Voice Agent API。
3. Agent 执行明确控制（如“开灯”）或处理模糊需求（如“屋里有点暗”），展示 `EVENT → CONTEXT → MEMORY → POLICY → PLAN → TOOL → VERIFY` 轨迹。
4. 用户偏好可保存、查询、修改并在重启后恢复：第一版只做 `preferred_temperature`、`preferred_light_mode`、`preferred_curtain_position`，例如“记住我喜欢 26 度”“按我的习惯来”。
5. 真实事件触发自主决策：例如人体/暗光事件进入 Agent，在数据新鲜且授权成立时控制灯；`STALE`/`OFFLINE` 时不自治。
6. 心跳异常展示 `ONLINE → STALE → OFFLINE`、安全降级、人工提示；恢复后先重新取状态并同步，再恢复自治。

### 2. 开发闭环：稳定演示 CodeArts + Skills

现场不冒险让 CodeArts 真实开发/烧录一个完整新设备；固定为可复现的 **`PLAN_ONLY`** 演示：

```text
“我想增加一个空气质量传感器”
→ semantic bridge 识别为 codearts_dev
→ 弹出/启动 CodeArts CLI
→ inspect-aiot-project 等项目 Skills
→ 判断 CREATE_DEVICE / EVOLVE_DEVICE
→ 输出跨层影响、修改计划和验证矩阵
```

这要证明 CodeArts 不只是后台用过的工具，而是作品可见的工程能力；同时避免现场修改、凭据、云端写入和烧录带来的不确定性。

## 现场功能清单与完成标准

| 功能 | 完成标准 |
| --- | --- |
| 平板语音入口 | 本地 KWS 识别“小星小星”；唤醒后以 16 kHz PCM 进入华为 SIS 流式 ASR，并将最终文字传入统一文本入口；UI 清楚显示等待唤醒、云端聆听、识别、派发和错误状态。 |
| Agent 语义安全 | 至少固定回归 15 句典型指令/拒绝语句；记录“原始文本 → 语义意图 → Agent canonical text”，目标是不会乱执行。 |
| 偏好记忆 | 偏好可重启恢复，并在“按我的习惯来”中被命中和展示。 |
| 自主决策 | Mock 阶段先演示 `motion false→true`、`BRIGHT→DARK`；真机阶段由真实事件替代 Mock Source。 |
| 心跳降级 | Mock 和真机均应证明 STALE/OFFLINE 时拒绝自治、恢复后重新同步。 |
| 平板工作台 | 显示实时设备/虚拟设备状态、语音状态、Agent 轨迹、记忆命中、验证结果和故障告警；不是只显示“灯亮了”。 |
| 一键演示 | `start_demo.ps1`、`stop_demo.ps1`、`doctor_demo.ps1` 让现场不必手工开多个终端；启动后检查 Agent、语义桥、Gateway、CodeArts CLI、模型文件和硬件等待项。 |
| CodeArts 开发闭环 | 从平板输入到 CodeArts CLI、Skills、计划和验证矩阵全程可见，并可重复演示。 |

## 当前本地能做什么

当前检出中已经有可复用的基础，但尚未成为决赛演示系统：

- `agent/` 已有 Cangjie Product Agent 的 Planner、Tool、MemoryPipeline、`FailureRouter`、明确/模糊/自主事件分类，以及 STALE/OFFLINE 时保守拒绝自治的逻辑与测试基础。
- `gateway/` 已有状态、可用性、控制权和 HTTP/SSE 相关实现；可作为后续真实或 Mock 事件源的后端基础。
- `harmony/` 已是可构建的 ArkTS Stage 工程，且正式边界只调用 Product Agent 四接口；目前是 unsigned HAP。已具备不触及麦克风/SIS/Gateway 的 `VoiceController` 状态机与 Mock 输入，但没有 native KWS、麦克风权限或真机语音证据。
- `engineering/` 已有 CodeArts 工程规则、Skills、Validator 和只读审计入口，可用于固定的工程计划演示。
- WS63/IoTDA/实体灯链路有既有工程与历史实板基线；现场所需的两板、电池供电、传感器事件、无线稳定性和完整链路仍必须重新实测。
- `voice/` 已新增无凭据的 SIS 云端 ASR/RTTS 适配与受鉴权的平板 PCM relay；2026-09-15 已使用本机受控主账号凭据完成真实流式文字识别（“小星小星。”、“打开灯。”）和实时 TTS 16 kHz 音频生成/播放。桌面原型默认使用 Git 忽略的新版 sherpa-onnx 3M 级中文/英文 int8 Zipformer KWS 的 `chunk-8` 分块本地检测“小星小星”，命中后才调用 SIS；固定“我在”“请确认”音频会后台预缓存，SIS VAD 尾部已从 350 ms 收紧为 250 ms。音频夹具已通过，真人唤醒率、平板 KWS native bridge、端到端时延和 Product Agent 派发仍待验证。

当前本地已新增 `demo/semantic_bridge.py`、`demo/preference_memory.py` 和 `demo/plan_only.py`：15 句固定文本可安全分类，三项偏好可本地重启恢复，PLAN_ONLY Prompt 可生成但不会自动启动 CodeArts。仍未找到 `demo/start_demo.ps1`、`demo/stop_demo.ps1`、`demo/doctor_demo.ps1` 或受控的 CodeArts 调用器。桌面端的 sherpa-onnx 运行时与模型已按安全边界放入 Git 忽略的 `.local/`，不等于 Harmony 平板已集成该模型。

## 还缺什么，以及只有一台电脑时现在就做什么

### P0：今天可完成，且不需要平板或开发板

- [ ] 冻结本文件中的架构与数据流，不再临时改变主链。
- [ ] 新建 `demo/start_demo.ps1`、`demo/stop_demo.ps1`、`demo/doctor_demo.ps1`；允许 Gateway 使用 Mock/测试模式，输出每项健康检查和 `[WAIT]` 的硬件依赖。
- [x] 实现语义桥：`demo/semantic_bridge.py` 将语音、键盘和 Mock 的文本安全分类；15 句固定话术回归记录原文、分类与 canonical text。当前仅完成本地分类，尚未作为 Harmony/relay 的网络服务接入。
- [x] 固化 `PLAN_ONLY` CodeArts 演示 Prompt：`demo/plan_only.py` 只接受工程规划分类，输出 Skill、设备分类、影响面、计划与验证矩阵要求，并明确禁止写入/烧录。受控 CLI 调用器仍待实现。
- [x] 新建 Harmony `voice/` 分层骨架：`VoiceController`、`VoiceState`、`WakeWordDetector`、`CommandRecognizer`、`VoiceCommandDispatcher`；状态固定为 `IDLE / LISTENING_WAKEWORD / AWAKE / LISTENING_COMMAND / RECOGNIZING / DISPATCHING / ERROR`。
- [x] 实现 Mock Voice Backend 与按钮驱动的 UI 状态切换，让“Mock 语音”走 `VoiceController → Dispatcher → Agent` 链；这是 unsigned HAP 的软件验证，不代表麦克风或设备真机链路。
- [x] 添加麦克风权限和运行时授权框架；准备语音 UI 与 Agent 轨迹区。无平板时先通过编译和 Mock 验收。
      （2026-09-15 完成：`MicrophonePermission.ets` 运行时申请 + `module.json5` 声明 `ohos.permission.MICROPHONE`，
      对话界面新增「语音（小星）」卡片；静态边界测试与 unsigned HAP 构建通过。**真机授权弹窗、采集与 relay 未验证**。）
- [x] 平板语音链路接线（刘川，2026-09-15）：`VoiceDeployment`（受控注入，环回地址/短令牌 fail closed）
      → `RelayAsrClient`（`ws(s)` + `Bearer`，令牌不写日志）→ `MicrophoneSource`（16 kHz / 单声道 / S16LE，40 ms 帧）
      → `MicrophoneCommandRecognizer` → `VoiceController` → `submitVoiceText()` → `AgentClient.submitRequest()`。
      **当前用「手动唤醒」代替唤醒词**；native KWS 桥与平板真机链路仍待完成。
      说明：`harmony/docs/VOICE_MODEL_SETUP.md`、`harmony/docs/TABLET_VOICE_RUNBOOK.md`。
- [ ] 在 Git 忽略的 `.local/models/kws`、`.local/models/vad`、`.local/models/asr` 准备模型；建立 `harmony/docs/VOICE_MODEL_SETUP.md`，记录来源、版本、SHA-256、大小、HAP 打包策略和部署路径。
- [x] 实现持久化 `PreferenceMemory`（保存/查询/更新/重启恢复/测试）：当前限定为三项偏好并写入 Git 忽略的 `.local/demo/preferences.json`；偏好展示和“按我的习惯来”的 Agent 策略接入仍待实现。
- [ ] 实现 `AutonomySupervisor` 与 `MockEventSource`/`GatewaySseEventSource`；先以 Mock 贯通事件到验证的演示轨迹。
- [ ] 用 Mock 覆盖心跳退化、拒绝自治、恢复重同步；编译完整 HAP，提前消灭 ArkTS、资源、权限和签名配置问题。

### P1：平板和两块板到位后只做“真机验证”

- [ ] 在目标平板把 3M 级 int8 KWS 以 `ArkTS VoiceController → N-API → arm64 native bridge` 方式集成；逐项验证 OpenHarmony ABI/推理后端、麦克风 16 kHz PCM、模型资源加载、后台切换、耗电与 20 次唤醒 + 20 次非唤醒。桌面 Python/Windows 运行时、SIS 凭据和 TTS 缓存不得进入 HAP。
- [ ] 验证平板→电脑 relay→华为 SIS 的最终文字、interim 文字和端到端时延；若端侧 ONNX 后端不可用，只替换 native 推理后端，不改变 N-API、关键词文件和 relay 协议。
- [ ] 验证平板到电脑的 Wi-Fi 访问、Agent/Gateway 可达性和断网提示。
- [ ] 重新验证真实灯控、光敏/PIR 自主事件、温湿度/OLED 展示、真实 SSE 事件和心跳失联/恢复。
- [ ] 验证两板全无线、电池/充电宝续航、上电顺序、网络重连和连续演示稳定性。
- [ ] 固化 3 分钟演示脚本、备用 Mock 降级方案和全部现场 Prompt；真机不能稳定时，明确展示 Mock，不伪造真实外设结果。

## 两人分工

| 人员 | P0 主责 | P1 主责 |
| --- | --- | --- |
| 晨旭 | Demo 一键脚本、语义桥/固定话术、CodeArts `PLAN_ONLY` 现场流程、Agent Memory/Autonomy/Heartbeat Mock、演示脚本与证据。 | Gateway/IoTDA/两板无线链、事件与心跳真机验证、CodeArts 展示控场。 |
| 刘川 | Harmony 语音状态机、Mock Voice Backend、麦克风权限、语音/Agent 轨迹 UI、模型集成和 HAP 构建。 | 平板端真实 KWS/VAD/ASR、网络联调、HAP 安装与现场交互体验。 |

双方每天只通过三项接口对齐：`submitNaturalLanguage(text)` 的请求/返回、Agent 轨迹事件 Schema、`doctor_demo.ps1` 的健康检查输出。这样语音输入、Agent 后台和硬件验证可并行，不互相阻塞。

## 成功定义

在硬件未到位前，目标不是假装完成真机能力，而是达到：

```text
[完成] 一键启动与自检
[完成] 语义桥固定话术回归
[完成] CodeArts PLAN_ONLY + Skills 演示
[完成] 偏好记忆、自治、心跳的 Mock 演示
[完成] 平板语音状态机、Mock 输入和 HAP 编译
[准备] 模型、真机验收脚本和现场 Prompt
[等待] 平板和两块星闪派的物理验证
```

这样设备到位后，剩下的是针对 KWS/ASR、网络、传感器、灯控和续航的**验证**，而不是临场开发。

## 依据与维护

- 需求来源：<https://chatgpt.com/share/6aa91096-5df0-83ea-b258-21dc6106a50e> 的最终对话结论。
- 本地能力核对：当前 `agent/`、`gateway/`、`harmony/`、`engineering/`、`hardware/` 树；对话里未在当前检出发现的脚本/模块均按缺口处理。
- 新增实测结论须同步更新本文件，并注明是 Mock、软件构建、历史实板基线还是本次真机验证。
