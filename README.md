# 揭榜挂帅

面向真实开发板、真实传感器和真实执行器的端云协同 Agent 比赛工程。仿真设备、固定假数据和 UI 动画不能作为比赛完成证据。

## 模块

| 目录 | 内容 | 状态 |
|---|---|---|
| [`book/`](book/) | 比赛目标、架构、路线与当前事实 | 持续维护 |
| [`hardware/`](hardware/) | 实体硬件固件、配置、构建烧录与测试 | WS63 实板已接入 IoTDA/Gateway |
| [`gateway/`](gateway/) | Python 真实 IoTDA Gateway；Node.js 离线模拟参考 | 实板闭环已验证 |
| [`agent/`](agent/) | 契约模型、Mock Adapter、Planner、Tool 与场景测试 | Mock 已验证，待真实 Gateway |
| [`harmony/`](harmony/) | OpenHarmony / ArkTS 交互界面 | 仅页面源码，待补齐工程 |

## 当前入口

```powershell
pwsh -File .\hardware\ws63\workflow.ps1 -Action Init
pwsh -File .\hardware\ws63\workflow.ps1 -Action Doctor
pwsh -File .\hardware\ws63\workflow.ps1 -Action Build
powershell -ExecutionPolicy Bypass -File .\agent\build.ps1 -Tests
$env:PYTHONPATH = ".\gateway"
python -m unittest discover -s .\gateway\tests -v
pwsh -File .\gateway\run.ps1 -Action Doctor -CredentialDir <华为云凭据目录>
pwsh -File .\gateway\run.ps1 -Action Serve -CredentialDir <华为云凭据目录>
node .\gateway\tests\run.js # 无硬件时运行 Node.js 模拟参考测试
```

WS63 `v0.2.2` 已完成实板烧录、IoTDA 上报/命令/回读、Gateway 双向接入和 `command_result` 契约修复验收。固件身份与实板证据见 [`hardware/ws63/NOTES.md`](hardware/ws63/NOTES.md)。烧录前先阅读 [`hardware/ws63/README.md`](hardware/ws63/README.md)，比赛完成度见 [`book/CURRENT_STATE.md`](book/CURRENT_STATE.md)。
