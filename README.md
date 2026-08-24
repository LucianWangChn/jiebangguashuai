# 揭榜挂帅

面向真实开发板、真实传感器和真实执行器的端云协同 Agent 比赛工程。仿真设备、固定假数据和 UI 动画不能作为比赛完成证据。

## 模块

| 目录 | 内容 | 状态 |
|---|---|---|
| [`book/`](book/) | 比赛目标、架构、路线与当前事实 | 持续维护 |
| [`engineering/`](engineering/) | Device Manifest、Capability/Interface Registry、通用任务/结果、Engineering Memory、Rule、Skill 与验证脚本 | 仓库项目资产软件基线已验证 |
| [`hardware/`](hardware/) | 实体硬件固件、配置、构建烧录与测试 | WS63 实板已接入 IoTDA/Gateway |
| [`gateway/`](gateway/) | Python 真实 IoTDA Gateway；Node.js 离线模拟参考 | 实板闭环已验证；2026-08-24 云端只读 Doctor 与应用侧 MQTT 双 Topic 订阅验证通过 |
| [`agent/`](agent/) | 契约模型、Mock/Real Adapter、Planner、Tool、Memory 与场景测试 | localhost RealGatewayAdapter 软件链已验证（49/49）；Agent HTTP API 10/10 实测；实体链待验 |
| [`harmony/`](harmony/) | OpenHarmony / ArkTS 交互界面 | Stage 骨架 + 页面已接入 Agent API，HAP 已在 ASCII 副本构建；真机展示待补 |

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
pwsh -File .\gateway\run.ps1 -Action Doctor -CredentialDir <华为云凭据目录>
pwsh -File .\gateway\run.ps1 -Action Serve -CredentialDir <华为云凭据目录>
node .\gateway\tests\run.js # 无硬件时运行 Node.js 模拟参考测试
```

WS63 `v0.2.2` 已完成实板烧录、IoTDA 上报/命令/回读、Gateway 双向接入和 `command_result` 契约修复验收。Agent 到 localhost 假 Gateway 的真实 stdx HTTP/SSE 软件链也已通过；这不等于 Agent 到正式 Python Gateway 和实体 WS63 的 E2E。固件身份与实板证据见 [`hardware/ws63/NOTES.md`](hardware/ws63/NOTES.md)，当前边界见 [`book/CURRENT_STATE.md`](book/CURRENT_STATE.md)。
