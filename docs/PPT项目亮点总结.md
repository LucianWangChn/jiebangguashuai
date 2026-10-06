# 项目亮点速览（PPT 素材）

> 用途：可直接摘取到 PPT 页面的亮点、硬数字、页面落位与口径边界。
> 事实核对：2026-09-17，工作树 `finals/integration`，HEAD `00fd56b`。
> 口径纪律：每条亮点都绑定证据等级（E0–E5，定义见 [`../book/ROADMAP.md`](../book/ROADMAP.md)）。
> 未实测的事实保持 `UNKNOWN`，**不上 PPT 当成绩**；软件证据不得冒充实体闭环。

---

## 〇、可用的主张句（封面 / 开场 / 收口）

| 位置 | 文案 |
|---|---|
| 主标题 | 一个智能体，两个闭环 |
| 副标题 | 基于华为云码道智能体的端云协同 AIoT 智慧空间自主决策系统 |
| 开场钩子 | 普通智能家居：说一句话，灯亮了。我们的系统：灯亮了，是**真的**亮了——回读核验过的亮；而且这个系统**还能自己长出新的能力**。 |
| 电梯句 | 真板、真云、真执行——同一个 Agent 一边服务用户，一边帮系统成长。 |
| 收口句 | 把「接入新设备」从玄学，变成可发现、可验证的工程流水线。 |

---

## 一、八个可讲透的亮点（按说服力排序）

### 亮点 1｜真设备闭环做到 E5，而不是"请求已发送"
- **一句话**：用户 → 平板 → Product Agent 四接口 → Gateway → IoTDA → WS63 实板 → 真实回读，全程真实硬件，**四步命令全部 SUCCESS 且真实回读**（E5）。
- **凭什么**：平板 R901 经 hdc 装签名 HAP，首页 REMOTE 按钮 → 授权 → Agent → Gateway → IoTDA → 板子 `set_control_mode REMOTE` 回读成功（`seq 576`）；随后 `开灯→ON`、`关灯→OFF`、`恢复 AUTO`（`seq 594` 等）全部 SUCCESS。
- **PPT 怎么放**：做一张链路图，四个环节各贴一个真实证据标签（`SUCCESS` / 回读状态 / `seq`），并明确写 `E5`。
- 来源：[`../book/CURRENT_STATE.md`](../book/CURRENT_STATE.md)、[`../book/project.json`](../book/project.json)（`exact_agent_device_control`）。

### 亮点 2｜把判定标准从"命令已下发"升级为"结果已校验"
- **一句话**：`感知—规划—执行—回读—确认` 四步判定，云端"已接收"不等于设备"已执行"；确认不了就返回 `UNKNOWN`，**绝不猜成功**。
- **凭什么**：`set_light` 只有收到设备 ACK **且影子回读一致**才返回 Tool `SUCCESS`；网络超时/IoTDA 无法指定设备侧 `request_id` 时，Gateway 缓存 `UNKNOWN` 再经影子确认，避免盲目重复执行；Agent 对 5xx、非法响应、`request_id` 错配一律 `UNKNOWN / RESULT_TIMEOUT`。
- **PPT 怎么放**：左右对比——「普通系统：请求已发送 ✓」 vs 「本系统：设备回读 SUCCESS ✓ + 实体灯状态」。
- 来源：[`../gateway/README.md`](../gateway/README.md)、[`../agent/README.md`](../agent/README.md)。

### 亮点 3｜端侧离线唤醒：没说唤醒词之前，出端音频严格 0 字节
- **一句话**：唤醒在平板本地 CPU 离线完成（sherpa-onnx Zipformer 3M int8），命中「小星小星」才向电脑推流；唤醒后音频经局域网 relay 走华为云 SIS 流式 ASR，回答走 SIS RTTS。
- **凭什么**：`NativeKwsWakeWordDetector.ets` 基于 OpenHarmony 官方 `sherpa_onnx-1.13.3.har`，模型解压至应用沙箱；`RelayVoiceSession.ets` 实现 **"一只麦克风、两个消费者"严格门控**——未唤醒前 0 字节 PCM 出端；AK/SK 与 SIS Python SDK 均不进入 HAP。
- **PPT 怎么放**：一句狠话 + 一个数字——「未唤醒出端音频：**0 字节**」，配平板"等「小星」"界面截图。
- 来源：[`../HANDOVER.md`](../HANDOVER.md)、[`../voice/README.md`](../voice/README.md)。

### 亮点 4｜彻底去掉 USB 数据线 + 现场开箱即用
- **一句话**：平板与电脑只要连同一手机热点，拔掉 USB 全链路正常；应用冷启/热启/点图标打开即进入"在线"与"等「小星」"，现场零命令行介入。
- **凭什么**：核心端口严格只绑 `127.0.0.1`（Gateway 8787、Agent 8790），**只对外暴露**语义桥 8795 与语音中继 8796；移除全部"请由部署层注入…"红色阻断横幅，内置开箱即用默认配置并持久化 Token；平板前台常亮（SDK 23 `setWindowKeepScreenOn(true)`）。
- **PPT 怎么放**：架构图上下分栏——「对内隔离：仅 127.0.0.1」/「对外暴露：8795、8796」，右下角注"无 USB 数据线"。
- 来源：[`../HANDOVER.md`](../HANDOVER.md)。

### 亮点 5｜CodeArts 不是外围工具，而是可审计的工程执行引擎
- **一句话**：6 个原创项目 Skill + 机器可读 Registry/Manifest + 确定性验证脚本 + 持证只读 Runner，真实 CodeArts CLI 调用全链 PASS。
- **凭什么**：真实 evidence `20260824-143857-2d4f13c18ab3`，session `ses_fcd815e86ffer5RHzFOGXwrq11`，CLI `26.8.8` —— 72 个 JSONL 事件、6/6 白名单命令、30 次 read、**18/18 必读覆盖**、**无写工具**、11 组 Git 完整性全对、凭据值扫描与清理通过；Launcher 校验当前用户独占 ACL、只投影最小子进程环境、`finally` 清除副本。
- **六项原创 Skill**：`create-device`、`evolve-device`、`inspect-aiot-project`、`propagate-interface-change`、`record-engineering-memory`、`verify-engineering-change`。
- **PPT 怎么放**：Skill 名称六宫格 + 右侧"审计通过项"清单（数字直接抄上面）。
- 来源：[`../engineering/README.md`](../engineering/README.md)、[`../.codeartsdoer/skills/`](../.codeartsdoer/skills/)、[`../book/project.json`](../book/project.json)。

### 亮点 6｜E0–E5 证据分级 + R1–R4 权限门：工程治理本身就是亮点
- **一句话**：把"完成"定义成可复核的等级，而不是一句形容词——Build、烧录、正确启动、云链路、实体行为、完整 E2E 是**互相独立**的证据门；低等级证据不得冒充高等级结论。
- **凭什么**：风险分级 `R0_READ_ONLY / R1_REPO_EDIT / R2_BUILD_TEST / R3_CLOUD_MUTATION / R4_FLASH_OR_PHYSICAL`，**每次烧录和每轮云端写操作都需要当轮单独授权**；离线 `Cloud Change Plan` / `Device Deployment Preflight` 只是申请授权的材料（当前 `apply=false`），**不是** AuthorizationGrant 或执行证据；事实冲突时以新鲜实测与现行代码为先，无法确认的值保持 `UNKNOWN`。
- **PPT 怎么放**：单独一页。这是评委在同类作品里最少见、也最容易被追问的部分——先讲清楚，后面所有"真实"才站得住。
- 来源：[`../book/ROADMAP.md`](../book/ROADMAP.md)、[`../engineering/README.md`](../engineering/README.md)、[`../AGENTS.md`](../AGENTS.md)。

### 亮点 7｜三个隐藏的工程硬骨头（有量化结果，讲深度最有效）
1. **音频实时率 0.67× → 2×**：厂商 SIS SDK `send_audio` 按 4000 字节切片、每片 `sleep(0.06)`；平板一帧仅 1280 字节（40 ms），逐帧调用等于"60 ms 睡眠换 40 ms 音频"，平板实测送 30 s 而 relay 只收到 **11.24 s（37%）**。修复：攒到 8000 字节再发 + 独立 drain 任务消费有界队列（`MAX_PENDING_FRAMES=400`），接收循环绝不等云端写入 → 实测 500 帧/20.00 s 零反压，`send_audio` 单次耗时 61.5 ms → 19.6 ms。
2. **VAD 收口 250 ms → 700 ms**：250 ms 时"帮我把灯打开"被截成"帮我把灯"（"灯"后的换气停顿就够云端提前出结果）；改 700 ms 后同句一次通过，代价仅收口慢 450 ms。
3. **`00401017 FileTransfer Failed` 三层根因**：内置 Native 引擎后 HAP 从数百 KB 涨到 **46.5 MB** → USB Bulk 管道重置；换的线是纯充电线（无 D+/D-）导致设备都不识别；新装应用被 `bm` 强制要求签名。解法：绑定 `signingConfig: default` 出签名 HAP + 改用 HDC 局域网 TCP（`hdc tmode port 10178` + `tconn`）以 **2.8 MB/s、16 秒**直传安装。
- **PPT 怎么放**：每块骨头一小段"现象 → 根因 → 量化结果"，三块一页或各半页。**量化前后对比**是这一页的全部力量。
- 来源：[`../voice/README.md`](../voice/README.md)、[`../HANDOVER.md`](../HANDOVER.md)。

### 亮点 8｜跨 5 个技术栈 + 双记忆 + 一个 Agent 两个闭环
- **一句话**：不把"运行智能体"和"工程智能体"割裂成两套系统——同一个统一 Agent 维护设备能力、用户状态、任务上下文与工程知识。
- **凭什么**：运行闭环 `理解 → 决策 → 执行 → 感知 → 学习`；开发闭环 `规划变更 → 校验 → 执行 → 验证 → 沉淀经验`；偏好记忆可持久化并在"按我的习惯来"中命中；工程记忆区分 `ACTIVE`（14 条）与隔离态 `CANDIDATE`（5 条），**CANDIDATE 不参与检索、不得补写设备事实或授予 R3/R4 权限**。
- **PPT 怎么放**：一张"一个 Agent 两个环"的环图（运行环 + 开发环），中间是统一 Agent。
- 来源：[`../demo/INTEGRATION_STATUS.md`](../demo/INTEGRATION_STATUS.md)、[`../engineering/memory/records.yaml`](../engineering/memory/records.yaml)。

---

## 二、可直接上 PPT 的硬数字

### 端云链路与现场形态

| 指标 | 数值 | 口径 |
|---|---|---|
| 现场设备 | 1 台电脑 + 1 台鸿蒙平板 + 2 块 WS63（ROOM_NODE / ENV_NODE） | 平板唯一人机入口 |
| 有线数据连接 | **0**（仅供电；平板↔电脑走同一手机热点） | 决赛集成实测 |
| 对外暴露端口 | **2**（语义桥 8795、语音中继 8796） | 8787/8790 严格只绑 `127.0.0.1` |
| HAP 体积 | 46.5 MB（内置 sherpa-onnx 1.13.3 + Zipformer 3M int8） | 端侧离线模型随包 |
| HAP 安装 | HDC 局域网 TCP，2.8 MB/s，16 秒 | 替代 USB 直传 |
| 未唤醒出端音频 | **0 字节** | 严格门控 |

### 语音链路

| 指标 | 数值 |
|---|---|
| 麦克风采样 | 16 kHz / 单声道 / S16LE / 40 ms 帧（KWS 检测帧 80 ms） |
| 唤醒词 | 「小星小星」（本地离线，关键字分数 1.5、阈值 0.25） |
| 云端识别 | 华为 SIS 实时 ASR `pcm16k16bit` / `chinese_16k_general`，interim + final |
| 收口参数 | VAD tail 250 → **700 ms**（修复截断） |
| 音频成块 | `SIS_AUDIO_FLUSH_BYTES = 8000`；实时率 **0.67× → 2×**；单次发送 61.5 → 19.6 ms |
| 播报 | SIS RTTS 16 kHz；固定"我在""请确认"后台预缓存 |

### 测试与证据（已归档的验证计数）

| 项目 | 结果 |
|---|---|
| Gateway Python 单测 | **74/74** |
| Gateway Node 契约 + 模拟闭环 | **21/21**（2026-09-17 本机复跑 21 PASS） |
| Agent `RealGatewayAdapter` | **51/51** |
| Agent `ProductAgentService` | **18/18** |
| Engineering Harness 单测 | **30/30** |
| Engineering Validator | **48 项** |
| Harmony 边界测试 | **25 项**（决赛语音版 `test_voice_tablet_boundary.py` **30/30**） |
| WS63 无硬件回归 | **8/8** |
| 非默认诊断 relay 冒烟 | **10/10** |
| R3/R4 风险门（Cloud Plan / Device Preflight） | **15 项 PASS** |
| CodeArts 只读审计 | Launcher → 严格 Doctor → Runner → checker **全链 PASS**（evidence `20260824-143857-2d4f13c18ab3`） |

### 工程资产规模

| 指标 | 数值 |
|---|---|
| 仓库文件 / 行数 | 540 个文件 / 约 **73,500** 行（含文档与配置） |
| 其中代码行 | 约 **48,900** 行 |
| 分语言 | 仓颉 9,895 ｜ Python 17,132 ｜ ArkTS 4,671 ｜ C 2,898 ｜ JavaScript 6,763 ｜ PowerShell 7,550 |
| Git 跟踪文件 | 334 |
| 原创 Skill | **6** 个 |
| Engineering Memory | 14 `ACTIVE` + 5 `CANDIDATE` |
| 契约 | Device Contract `v0.1-rc1`（状态/事件/命令/结果四类 + JSON Schema）；env-sensing `0.2-env-draft1` |
| 固件 | WS63 `v0.2.2`（ROOM_NODE），SHA-256 `7fb4f02c…`，`boot-8716f80374262770` |

---

## 三、九项 PPT 要求的亮点落位建议

| PPT 要求 | 建议落位亮点 |
|---|---|
| 1 场景背景与痛点 | 亮点 6（证据与权限治理）+「通用代码智能体触达不了物理世界」 |
| 2 需求拆解 | 亮点 8（一个 Agent 两个闭环的拆法） |
| 3 系统架构设计 | 亮点 1（E5 链路图）+ 亮点 4（端口分层与无 USB） |
| 4 **使用 CodeArts 辅助开发及调试** | 亮点 5（6 Skill + 审计通过项 + 真实 session）；建议再放一张 CodeArts 会话/证据截图 |
| 5 解决方案 | 亮点 2（结果已校验）+ 亮点 3（端侧离线语音） |
| 6 核心技术难点与解决思路 | **亮点 7（音频实时率 / VAD 截断 / FileTransfer 三层根因）——这一页最能证明深度** |
| 7 测试报告 | 第二节「测试与证据」表（建议把 21/21 的复跑日期写上） |
| 8 落地效果评估 | 亮点 1 + 真机三幕演示结果（开灯 / 回家习惯 / 码道联动） |
| 9 场景扩展性说明 | 亮点 5、8（CREATE_DEVICE / EVOLVE_DEVICE 模板与 Skill 可迁移） |

---

## 四、真实性边界（**必须**如实标注，否则容易被追问翻车）

1. **环境温湿度链路未打通**：room 板主循环在 SLE 链路建立后约 1–2 秒疑似停摆（根因未定位），`ENV_DEVICE_JSON` 未观察到，env 数据面未通；`env_node_01` 仍为 `UNBOUND` 草案，仅 E1。**不得宣称温湿度能力已成立。**
2. **真人唤醒率未统计**：KWS 参数仅在合成语音夹具上通过；真人 20 次唤醒 + 20 次非唤醒的漏唤醒/误唤醒指标待补。**不要写"唤醒率 99%"这类无来源数字。**
3. **部分偏好是 `deferred`**：`preferred_light_mode` 走真实执行链；亮度 65%、窗帘 OPEN、空调 26 °C 只作结构化长期偏好命中与展示，**在相应 Tool 注册前不会伪造执行成功**。
4. **AutonomySupervisor 还不是常驻服务**：有 `ONLINE/STALE/OFFLINE` 安全门与 Mock 测试，但后台常驻、真实 Gateway 事件订阅、心跳巡检未完成。
5. **CodeArts 现场只到 `PLAN_ONLY`**："自动按 Enter"只是自动启动规划，**不等于**自动 coding / build / flash；公共 Runner 当前仍只支持 `READ_ONLY_AUDIT`。
6. **HAP 不声明 reproducible build**：每轮 raw SHA 只绑定当次产物；不声明任意 OpenHarmony 发行版兼容。

---

## 五、本次核对记录（可复现）

- **本机新复跑**：`node .\gateway\tests\run.js` → **21 PASS / 0 failures**（2026-09-17）。
- **本机未能复跑**（记录在案，不代表失败）：
  - `python engineering/scripts/validate_engineering.py`：本机缺 `PyYAML`；
  - Gateway Python 单测：本机缺 `jsonschema`；
  - `hardware/ws63/tests/run.ps1`：本机未安装 PowerShell 7（脚本内部 `& pwsh`）。
  - 补依赖后可复现：`python -m pip install -r gateway/requirements.txt pyyaml`，并安装 PowerShell 7。
- **静态核对**：`.codeartsdoer/skills/` 确为 6 个 Skill；`engineering/memory/records.yaml` 确为 14 `ACTIVE` + 5 `CANDIDATE`；`harmony/entry/src/main/ets/voice/NativeKwsWakeWordDetector.ets` 存在且 import `sherpa_onnx`。
- **事实来源**：[`../README.md`](../README.md)、[`../book/CURRENT_STATE.md`](../book/CURRENT_STATE.md)、[`../book/project.json`](../book/project.json)、[`../book/ROADMAP.md`](../book/ROADMAP.md)、[`../HANDOVER.md`](../HANDOVER.md)、[`../demo/INTEGRATION_STATUS.md`](../demo/INTEGRATION_STATUS.md)、各模块 README。
