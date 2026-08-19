# CURRENT STATE

> 状态日期：2026-08-19  
> 可信级别：初始盘点，尚未完成实体核验。

## 1. 已确认的方向决定

- `CURRENT_VERIFIED`：比赛能力不允许使用软件仿真设备代替真实开发板。
- `CURRENT_VERIFIED`：产品 Agent 同时支持用户指令和主动自治。
- `CURRENT_VERIFIED`：AIoT 是产品 Agent 的能力域之一，不是产品全部。
- `CURRENT_VERIFIED`：本书供 Codex、开发 Harness 和两名开发者使用，不是产品 Agent 的巨型提示词。
- `CURRENT_VERIFIED`：产品 Agent 不应因过严提示词被降级为固定流程机，应保留深度推理与重规划能力。

## 2. 从工作区发现、尚待实物复核

- `CURRENT_REPORTED`：存在仓颉 Agent 工程 `SmartHomeAgent/`。
- `CURRENT_REPORTED`：存在 OpenHarmony 工程 `Harmony/SmartHomeCentral2/`。
- `CURRENT_REPORTED`：存在 WS63 工程 `fbb_ws63/` 及智能家居样例。
- `CURRENT_REPORTED`：存在 IoTDA、构建、串口和验证相关工具。
- `CURRENT_REPORTED`：旧代码中存在 30 台云设备孪生、多房间大屏和像素小屋。
- `PARTIAL`：旧文档声称心跳、影子回读、安全确认等能力已经编码，但仍需按新方向逐项核验实体闭环。

## 3. 已发现的方向冲突

根目录 `README.md` 和部分旧文档把 30 台 MQTT 设备孪生描述为真实云设备主线。这与老师明确提出的“全部实体开发板、不要仿真”不一致。

处理决定：

- 旧文档暂不删除；
- 旧仿真代码暂不删除；
- 它们不再具有比赛验收权威；
- 后续通过资产审计决定保留、隔离、降级或删除。

## 4. 当前未知项

- 实际拥有多少块 WS63 开发板；
- 每块板的型号、角色和可用状态；
- 实际传感器与执行器清单；
- 当前接线、串口和供电；
- 星闪真机链路当前是否已经跑通；
- WS63 是否已经使用真实凭据接入 IoTDA；
- OpenHarmony 真机安装与运行状态；
- CodeArts 项目、流水线和实体执行节点状态；
- 你和队友的技术主责；
- 比赛截止时间与阶段里程碑。

## 5. 下一批必须完成的工作

1. 实物逐板编号和拍照；
2. 填写 `model/physical-devices.yaml`；
3. 核验仓库边界和可构建目标；
4. 把旧能力映射为“保留/改造/隔离/删除候选”；
5. 明确第一个 E5 最小实体闭环；
6. 建立首个正式任务包和两人责任表；
7. 依据盘点结果升级本书到 v0.2。
