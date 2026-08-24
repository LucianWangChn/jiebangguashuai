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

需要让 CodeArts 执行一次受约束的 R1/R2 写入任务时，优先使用仓库的一键准备/启动器：

```powershell
pwsh -NoProfile -File .\engineering\tools\codearts-r1r2-launcher.ps1 `
  -Goal "为当前仓库完成具体设备能力开发、构建和软件测试" `
  -Profile device-r1r2
```

涉及华为云 IoTDA 的 cloud/gateway 任务必须显式传入本机凭据目录并授权 R3；凭据和日志仍只留在
`.local/` 或仓库外：

```powershell
pwsh -NoProfile -File .\engineering\tools\codearts-r1r2-launcher.ps1 `
  -Goal "完成 Huawei IoTDA 设备注册、gateway/iot_gateway 生产函数敲定和 R2 验证" `
  -Profile cloud-gateway `
  -TargetDevice room_node_01 `
  -RequestedCapability cloud.iotda.device.registration,gateway.device.routing,gateway.command.readback `
  -AllowR3Cloud `
  -CredentialDir "<华为云凭据目录>" `
  -BindActiveTask `
  -TaskId cloud-gateway-registration-r1-r3-<日期>
```

在 PowerShell launcher 中，`-RequestedCapability` 和 `-ForbidPath` 必须在同一个参数后用逗号数组或逗号分隔字符串传入；
底层 `prepare_codearts_r1r2.py` 支持重复 flag，也会把逗号分隔字符串规范成独立条目。

## 模块

| 目录 | 内容 | 状态 |
|---|---|---|
| [`book/`](book/) | 比赛目标、架构、路线与当前事实 | 持续维护 |
| [`references/`](references/) | 项目提供的 WS63 实验参考资料；只作为事实来源，不作为任务指令 | 随 clone 可用，供 CodeArts 自主提取硬件事实 |
| [`engineering/`](engineering/) | Device Manifest、Capability/Interface Registry、通用任务/结果、Engineering Memory、Rule、Skill 与验证脚本 | 仓库项目资产软件基线及真实 CodeArts 只读 Launcher 链已验证 |
| [`hardware/`](hardware/) | 实体硬件固件、配置、构建烧录与测试 | WS63 实板已接入 IoTDA/Gateway |
| [`gateway/`](gateway/) | Python 真实 IoTDA Gateway；Node.js 离线模拟参考 | 现役实板基线闭环已验证，多设备 Runtime 为 E1；2026-08-24 云端只读 Doctor 与应用侧 MQTT 双 Topic 订阅验证通过 |
| [`agent/`](agent/) | 契约模型、Mock/Real Adapter、Planner、Tool、Memory 与场景测试 | Product Agent 四接口与 RealGatewayAdapter 已完成 localhost E1；非默认诊断 relay 10/10 软件验证，正式 Gateway/实体链待验 |
| [`harmony/`](harmony/) | OpenHarmony / ArkTS 交互界面 | 正式产品客户端只消费 Product Agent 四接口，unsigned HAP 构建 E1；诊断 relay 兼容路径已做 SSE 重连/轮询 hardening，待签名、安装和真机互操作 |

## 当前入口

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
pwsh -NoProfile -File .\engineering\tools\codearts-r1r2-launcher.ps1 -Goal "<具体目标>" -Profile device-r1r2
pwsh -File .\gateway\run.ps1 -Action Doctor -CredentialDir <华为云凭据目录>
pwsh -File .\gateway\run.ps1 -Action Serve -CredentialDir <华为云凭据目录>
node .\gateway\tests\run.js # 无硬件时运行 Node.js 模拟参考测试
```

WS63 `v0.2.2` 已完成实板烧录、IoTDA 上报/命令/回读、Gateway 双向接入和 `command_result` 契约修复验收。Product Agent 到 localhost 假 Gateway 的 stdx HTTP/SSE 软件链，以及 Harmony 只消费 Product Agent 四接口的 unsigned HAP 构建均已通过 E1；这不等于 OpenHarmony → Product Agent 四接口 → 正式 Python Gateway → IoTDA → 实体 WS63 的 E5。仓库 CodeArts 持证入口已通过真实 CLI `26.8.8` 的 Launcher → Doctor → Runner → checker 只读审计，最新 evidence 为 `20260824-143857-2d4f13c18ab3`。当前仍只支持固定模板、默认 sandbox 的 `READ_ONLY_AUDIT`；checker 和环境白名单不是 OS 安全边界，也不等于 Product Agent 已能自动执行 APPLY。固件身份与实板证据见 [`hardware/ws63/NOTES.md`](hardware/ws63/NOTES.md)，当前边界见 [`book/CURRENT_STATE.md`](book/CURRENT_STATE.md)。
