# 当前状态

> 更新日期：2026-08-21。状态只描述当前证据支持的范围。

## 已完成

- 比赛方向已冻结：真实设备优先，软件仿真不计入核心证据。
- 仓库已按 `book/` 与 `hardware/` 分层；Agent 和 Harmony 代码尚未迁入。
- WS63 本机构建、烧录、串口和证据链已经跑通 YOCC 基线，达到 E2。
- 已确认当前润和板卡不能通过 CH340K 的 DTR/RTS 自动复位。
- smart-light 权威源码、SDK overlay、构建隔离、Memory 报告、确认门、双 RESET、串口验证和回归测试已固化。
- 隔离后的 smart-light 包已经通过 E1：链接 map 含 smart-light 且不含 YOCC。
- Device Contract v0.1-rc1 及 JSON Schema 已入库，Agent 可据此并行开发数据模型、Tool 和 Mock Adapter；真实 Gateway 传输接口尚未冻结。
- Agent 代码已入库：`agent/src/contract` 数据模型 + `agent/src/adapter` MockDeviceAdapter（模拟 WS63 + PIR + 光敏 + RGB 灯：AUTO 规则 / MODE_CONFLICT / REMOTE 控制 / 模式切换 / request_id 幂等 / 网络延迟与 UNKNOWN / 心跳与可用性 / 事件订阅 / 重启语义）。
- Agent 核心运行时已入库：`planner/`（ContextPlanner 三输入分类 + TaskPlanner 任务图 + BootstrapContext）、`tool/`（ToolRegistry + get_state/set_light/set_control_mode）、`failure/`（FailureRouter：Retry 复用 request_id / Degrade / EscalateToHuman / Abort）、`memory/`（MemoryPipeline 语义事件 E0-E5）。契约第 18 节三种场景（明确指令 / 模糊需求 / 事件驱动）与五条绝对规则（STALE/OFFLINE 不自治、超时 UNKNOWN 不推断、重试复用 request_id、AUTO 不 set_light、UNKNOWN 后回读确认）均有断言覆盖。自检入口 `agent/src/main.cj` 共 137 项断言全部通过（`powershell -File agent/build.ps1` 可复现，在仓库根目录运行会加载真实 `book/project.json` 与 `book/CURRENT_STATE.md`）。
- Agent 三场景自动化测试已入库：`agent/tests/`（`test_utils.cj` 测试辅助 + `test_scenario_a/b/c.cj`），覆盖契约第 18 节场景 A 明确指令「开灯」/ 场景 B 模糊需求「屋里有点暗」（含变体 B1 亮环境澄清不执行、B2 STALE 返回状态陈旧不自治）/ 场景 C 事件驱动 motion_changed（含变体 C1 未授权记录不执行、C2 STALE 不执行），共 65 项断言全部通过（`powershell -ExecutionPolicy Bypass -File agent/build.ps1 -Tests` 可复现，退出码 0；断言中的 reported.power/SUCCESS 只到 E1 软件层，非实体证据）。

## 部分完成

### PIR + 光敏 + RGB

实板曾观察到 RGB 自检并捕获 `SMART_LIGHT_BOOT`，但当次包同时残留 YOCC 任务，不能作为独立闭环验收。修正包尚未重新烧录，因此当前为 `PARTIAL`，不是 E4。

### 工程能力演化

仓库已具备可复用的 Prepare → Build → Preflight → Flash → Verify 工具链，但尚未由产品 Agent/CodeArts 在真实跨层任务中完整调用并验证。

## 尚未迁入或验证

- 产品 Agent 的真实传输适配（星闪网关/中枢、IoTDA 当前真实链路）：运行时已按 DeviceAdapter 接口实现，待接入真实 Adapter；
- OpenHarmony 应用代码及真机展示；
- 星闪网关/中枢的当前真实链路；
- IoTDA 当前真实板在线、命令和属性回读；
- PIR/明暗四状态矩阵和 30 分钟稳定性测试；
- OLED 集成；
- 故障降级与恢复（实板）；
- 任一 E5 英雄场景。

## 下一步

1. 烧录无 YOCC 的 smart-light 隔离包并取得 E2。
2. 完成 PIR × 明暗四状态矩阵，形成带板号、哈希、日志和实体影像的 E4。
3. 稳定后再集成 OLED。
4. 选择并迁入真实网关、Agent 与 Harmony 主线代码，建立 E5 最小闭环。

硬件细节和复盘见 [`../hardware/ws63/NOTES.md`](../hardware/ws63/NOTES.md)。
