# 揭榜挂帅

面向真实开发板、真实传感器和真实执行器的端云协同 Agent 比赛工程。仿真设备、固定假数据和 UI 动画不能作为比赛完成证据。

## 码道 / CodeArts 快速上手

Windows 新机器从 clone 到第一次真实只读审计的完整步骤见
[`engineering/README.md`](engineering/README.md#5-分钟完成第一次真实-codearts-调用)。最短路径是：

```powershell
git clone https://github.com/LucianWangChn/jiebangguashuai.git
Set-Location .\jiebangguashuai
python .\engineering\scripts\validate_engineering.py
codearts --version # 必须精确为 26.8.8
# 按 engineering/README.md 完成一次项目 Skill bootstrap 和本机 secret 初始化后：
pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -ValidateOnly
pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -Execute
```

成功的真实调用以 `CODEARTS_ENV_LAUNCHER_PASS evidence=...` 和该目录内
`runner/harness-verdict.json` 的 `verdict: PASS` 为准，不能以模型最终文字或离线单元测试代替。
AK/SK、CLI 缓存、session export 和 raw JSONL 只留在 Git 忽略的本机目录，不进入仓库。

## 模块

| 目录 | 内容 | 状态 |
|---|---|---|
| [`book/`](book/) | 比赛目标、架构、路线与当前事实 | 持续维护 |
| [`engineering/`](engineering/) | Device Manifest、Capability/Interface Registry、通用任务/结果、Engineering Memory、Rule、Skill 与验证脚本 | 仓库项目资产软件基线及真实 CodeArts 只读 Launcher 链已验证 |
| [`hardware/`](hardware/) | 实体硬件固件、配置、构建烧录与测试 | WS63 实板已接入 IoTDA/Gateway |
| [`gateway/`](gateway/) | Python 真实 IoTDA Gateway；Node.js 离线模拟参考 | 现役实板基线闭环已验证，多设备 Runtime 为 E1；2026-08-24 云端只读 Doctor 与应用侧 MQTT 双 Topic 订阅验证通过 |
| [`agent/`](agent/) | 契约模型、Mock/Real Adapter、Planner、Tool、Memory 与场景测试 | Product Agent 四接口与 RealGatewayAdapter 已完成 localhost E1；非默认诊断 relay 10/10 软件验证，正式 Gateway/实体链待验 |
| [`harmony/`](harmony/) | OpenHarmony / ArkTS 交互界面 | 正式产品客户端只消费 Product Agent 四接口，unsigned HAP 构建 E1；诊断 relay 兼容路径已做 SSE 重连/轮询 hardening，待签名、安装和真机互操作 |
| [`voice/`](voice/) | 唤醒词 + 华为 SIS 云端流式 ASR/TTS，以及平板 PCM relay | 端侧 native 唤醒（[`NativeKwsWakeWordDetector.ets`](harmony/entry/src/main/ets/voice/NativeKwsWakeWordDetector.ets)）与桌面侧唤醒两条路径并存；桌面侧真机链路已跑通（唤醒 → 云端识别 → 指令派发 → 小星朗读），真人唤醒率待统计 |
| [`tools/`](tools/) | 语义桥、IoTDA 设备注册、CodeArts 自动开发与 Agent Web 控制台 | 本地服务工具，按需启动 |
| [`demo/`](demo/) | 决赛演示的语义桥、偏好记忆、`PLAN_ONLY` 与自治监督 | 现场真实链路见 [`demo/FINALS_REAL_RUNBOOK.md`](demo/FINALS_REAL_RUNBOOK.md) |
| [`docs/`](docs/README.md) | 方案、剧本、手册与总结等说明性文档（索引见 [`docs/README.md`](docs/README.md)） | 随项目维护 |

> **赛事材料目录（按 [`.gitignore`](.gitignore) 留在本地，不入库）**：三个赛事各占一个顶层目录，工程代码与文档仍是三赛共用。
>
> | 赛事 | 目录 | 内容 |
> |---|---|---|
> | 华为开发者大赛 · 揭榜挂帅 | [`揭榜挂帅/提交作品/`](揭榜挂帅/提交作品/) | 提交三件套：整体介绍 PPT、视频演示、程序代码压缩包，以及报名表与报名截图、[`提交清单.md`](揭榜挂帅/提交作品/提交清单.md) |
> | 华为开发者大赛 · 揭榜挂帅 | `揭榜挂帅/展示视频/` | 成片与原始素材；只有 `揭榜挂帅/展示视频/转场与背景素材/` 入库，成片由 `.gitignore` 的 `成片输出/`、`视频素材/` 规则留在本地 |
> | 华为云 OPC 应用创新大赛 | `OPC创意大赛/OPC路演/` | 65 寸路演 PPT、渲染预览图与 `_work/` 中间产物 |
> | 中国国际大学生创新大赛 | [`国创赛/`](国创赛/) | 创赛 PPT、[`项目计划书/`](国创赛/项目计划书/)、外包交付包、参考与分析、定稿字体 |
>
> 三者的判定依据、逐文件归属与重复副本见 [`三赛分类说明.md`](三赛分类说明.md) 与 [`三赛文件分类清单.xlsx`](三赛文件分类清单.xlsx)。
> 成片与字幕的做法见 [`docs/视频制作/字幕生成说明.md`](docs/视频制作/字幕生成说明.md)。

## 当前入口

2026-10-28新版已发布：独立多设备新习惯、消息可读、3住户18场景的丰富记忆示例和真实码道五步回放。
443软件、48工程、22本机UI、24公网只读检查通过，原数据库内容与码道配置保留；详见HANDOVER。

2026-10-28本机新版：用户消息可读、多设备新习惯独立保存与调用、3住户18场景1000组模拟、
可追溯的多类型记忆概览和真实码道五步回放。443项软件回归通过，未调用新模型，尚未发布；详见HANDOVER。

2026-10-27 最新版已同步ECS：意图区分、来源时间/原话、六场景只读示例；码道Linux真实生成亮度候选并通过12项验收，待页面确认接入。
原5003经历保留；本机432回归与公网功能/界面验证通过。运行期权限漂移与规则模式限制见 [HANDOVER](HANDOVER.md) 最新段落。

2026-10-27 最新：[家庭](https://113.44.171.23/space-agent/)仅保留大幅全屋图与右侧对话，当前30台启用设备；
[记忆与开发](https://113.44.171.23/space-agent/insights)迁至独立页面，默认30个彩色节点，可缩放/拖动/筛选/搜索。
416项软件回归通过，本机及公网交互验收通过，既有数据库和1000组历史模拟记录保留。详细边界见交接顶部。
下方旧77设备/三分区为历史版本。

2026-10-27 最新：[星居AI云端演示](https://113.44.171.23/space-agent/)。十空间/77台虚拟家电同图俯视，
灯光与运行状态可见，点击详情、对话、计划、独立授权和回读已打通。1000组隔离模拟采集完成，
5003经历、6006任务、7000虚拟动作回执；初次997通过，修复后新库1000/1000，失败保留。
最终软件412项、工程48项及本机/公网浏览器验证通过。数据来自local_rules与脚本模拟住户，不是模型训练。
云实例尚未配置MaaS和码道环境；HarmonyOS6仍待接入。完整事实、报告与下一步见 [HANDOVER](HANDOVER.md) 顶部。
下方331项/四房间等为历史版本；历史实体赛证据要求不因本次云虚拟软件交付改变。


2026-10-27：`pwsh -NoProfile -File ./demo/start_personalized.ps1 -VirtualHome` 启动三分区家庭控制台，
四房间虚拟灯光、按住户隔离的记忆、计划授权和软件回读已接通。右上切换真实记忆与码道开发任务。
码道专用认证配置入口 `pwsh -NoProfile -File ./demo/configure_codearts.ps1`，隐藏输入，不在聊天中发送密钥。
真实码道已生成虚拟亮度能力，经独立12组合验收、确认接入、单独授权，书房亮度50%→60%回读成功。完整回归331项、工程校验48项通过；生成源码未被监督者改写，首次失败与验收修正单列留存。云部署和平板尚未接入。
下方 v0.8 描述保留为上一阶段；最新边界见 [交接文档](HANDOVER.md)与[虚拟家庭契约](book/contracts/virtual-home-service-contract.md)。


上一阶段智能体 v0.8 在口语选项承接基础上增加个人/整体条件范围、当前时态和反例检查；
283项软件回归通过。开发改为后台批量验证、稳定后统一更新预览；固定样本不是通用理解准确率。

当前优先完成智能体的记忆、经验使用、关系约束和自我纠正。用户已将后续交付目标调整为
华为 HarmonyOS 6 平板与云端虚拟家庭；本轮不做平板接线、云部署或实体联调。
历史硬件及比赛证据保留，虚拟家庭的软件状态不能冒充实体证据。

2026-10-26 个性化本机体验：`pwsh -NoProfile -File ./demo/start_personalized.ps1`。
支持按用户的场景教学、确认、跨会话恢复、临时例外、纠正和遗忘；默认本地规则、设备未连接，
新增真实任务经历、显式反馈与确认规律、条件三态检索、双方确认的共同空间约定及有预算的修正；
可编辑图谱呈现场景、经历和约定来源，高亮实际命中路径。支持用自然对话核对临时条件、记录反馈和纠正；关系仍为二人确认模式。
可用 `-Understanding maas` 显式接入已实测的 DeepSeek V4.1 Flash；默认仍为本地受限规则，
模型理解确认与设备授权分开，原话和来源可核查。
不代表 AgentArts 或实体闭环已验收。详见 [`tools/personalization/README.md`](tools/personalization/README.md)。

```powershell
pwsh -File .\hardware\ws63\workflow.ps1 -Action Init
pwsh -File .\hardware\ws63\workflow.ps1 -Action Doctor
pwsh -File .\hardware\ws63\workflow.ps1 -Action Build
powershell -ExecutionPolicy Bypass -File .\agent\build.ps1 -Tests
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --real-state room_node_01
$env:PYTHONPATH = ".\gateway"
python -m unittest discover -s .\gateway\tests -v
python .\engineering\scripts\validate_engineering.py
python .\engineering\scripts\project_doctor.py
pwsh -NoProfile -File .\engineering\tools\codearts-runner\internal\Test-CodeArtsAuditEvidenceUnit.ps1
python -m unittest engineering.tests.test_codearts_runner -v
python -m unittest engineering.tests.test_codearts_env_launcher -v
# 首次按 engineering/README.md 生成本机 .local/secrets/codearts.env；日常调用由 Launcher 先跑严格 Doctor，再启动真实 Runner：
pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -ValidateOnly
pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -Execute
pwsh -File .\gateway\run.ps1 -Action Doctor -CredentialDir <华为云凭据目录>
pwsh -File .\gateway\run.ps1 -Action Serve -CredentialDir <华为云凭据目录>
node .\gateway\tests\run.js # 无硬件时运行 Node.js 模拟参考测试
```

WS63 `v0.2.2` 已完成实板烧录、IoTDA 上报/命令/回读、Gateway 双向接入和 `command_result` 契约修复验收。Product Agent 到 localhost 假 Gateway 的 stdx HTTP/SSE 软件链，以及 Harmony 只消费 Product Agent 四接口的 unsigned HAP 构建均已通过 E1；这不等于 OpenHarmony → Product Agent 四接口 → 正式 Python Gateway → IoTDA → 实体 WS63 的 E5。仓库 CodeArts 持证入口已通过真实 CLI `26.8.8` 的 Launcher → Doctor → Runner → checker 只读审计，最新 evidence 为 `20260824-143857-2d4f13c18ab3`。当前仍只支持固定模板、默认 sandbox 的 `READ_ONLY_AUDIT`；checker 和环境白名单不是 OS 安全边界，也不等于 Product Agent 已能自动执行 APPLY。固件身份与实板证据见 [`hardware/ws63/NOTES.md`](hardware/ws63/NOTES.md)，当前边界见 [`book/CURRENT_STATE.md`](book/CURRENT_STATE.md)。
