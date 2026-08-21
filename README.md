# 揭榜挂帅

面向真实开发板、真实传感器和真实执行器的端云协同 Agent 比赛工程。仿真设备、固定假数据和 UI 动画不能作为比赛完成证据。

## 模块

| 目录 | 内容 | 状态 |
|---|---|---|
| [`book/`](book/) | 比赛目标、架构、路线与当前事实 | 持续维护 |
| [`hardware/`](hardware/) | 实体硬件固件、配置、构建烧录与测试 | WS63 Gateway 前能力已验收 |
| [`agent/`](agent/) | 契约模型、Mock Adapter、Planner、Tool 与场景测试 | Mock 已验证，待真实 Gateway |
| [`gateway/`](gateway/) | 传输边界设计、Device Contract 模型、REST/WS API、模拟源最小闭环 | 模拟闭环已验证，真实 IoTDA 源待实现 |
| [`harmony/`](harmony/) | OpenHarmony / ArkTS 交互界面 | 仅页面源码，待补齐工程 |

Gateway 模拟源最小闭环已完成（见 [`gateway/README.md`](gateway/README.md)），真实 IoTDA 源待实现。

## 当前入口

```powershell
pwsh -File .\hardware\ws63\workflow.ps1 -Action Init
pwsh -File .\hardware\ws63\workflow.ps1 -Action Doctor
pwsh -File .\hardware\ws63\workflow.ps1 -Action Build
powershell -ExecutionPolicy Bypass -File .\agent\build.ps1 -Tests
node .\gateway\tests\run.js          # Gateway 模拟最小闭环测试
node .\gateway\gateway.js --port 8080 # 启动 Gateway（模拟源）
```

WS63 `v0.2.2` 已完成实板烧录及 IoTDA 上报、命令、响应和影子回读；OLED 画面仍需人工确认。烧录前先阅读 [`hardware/ws63/README.md`](hardware/ws63/README.md)，当前比赛完成度见 [`book/CURRENT_STATE.md`](book/CURRENT_STATE.md)。
