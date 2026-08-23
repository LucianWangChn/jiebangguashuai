# 项目总纲

## 目标

构建运行在真实智能空间中的端云协同 Agent。它既能忠实执行用户对指定设备的明确指令，也能依据真实环境事件在授权范围内自治；面对新需求时，还能在人确认后修改、构建、部署并验证自身的 AIoT 能力。

AIoT 是 Agent 的能力域，不是产品的全部。比赛重点不是设备数量，而是少量场景的真实性、完整性、稳定性和可解释性。

## 不可违反

1. 核心能力必须落在真实开发板、传感器、执行器和通信链路上。
2. 仿真设备、固定假数据、软件孪生和 UI 动画不得作为比赛证据。
3. Build 成功不等于 Flash 成功，Flash 成功不等于正确应用启动，设备自报成功不等于实体闭环完成。
4. 用户明确指定设备和参数时，Agent 不得擅自替换或扩大目标。
5. 烧录、云端写操作和高风险自治必须保留授权门与人工兜底。
6. 未经实测的硬件事实必须标记 `UNKNOWN`，不得由 AI 按经验补写。
7. 正式产品主链路固定为 `OpenHarmony ↔ Agent ↔ Gateway ↔ IoTDA/设备`；OpenHarmony 不得绕过 Agent 直接承担设备控制客户端。

## 仓库模块

- `book/`：比赛目标、架构、路线、状态和机器可读事实。
- `hardware/`：实体硬件源码、配置、工具与测试。
- `agent/`：产品 Agent 运行时，迁入代码后建立。
- `harmony/`：OpenHarmony 应用，迁入代码后建立。
- `.local/`：本机路径和原始证据，永不提交。

## 权威文件

- [ARCHITECTURE.md](ARCHITECTURE.md)：产品与技术边界。
- [ROADMAP.md](ROADMAP.md)：比赛场景、证据等级和开发顺序。
- [CURRENT_STATE.md](CURRENT_STATE.md)：已经完成、尚缺什么。
- [contracts/DEVICE_CONTRACT.md](contracts/DEVICE_CONTRACT.md)：硬件、Gateway 与 Agent 共同遵守的设备语义契约。
- [project.json](project.json)：供 Agent 和工具读取的精简事实模型。
- [AGENTS.md](AGENTS.md)：在本仓库工作的规则。

历史聊天、逐轮日志、重复设计稿和已被当前结论替代的文档不是事实源，不在仓库中保留。
