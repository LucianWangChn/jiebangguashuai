# CURRENT STATE

> 状态日期：2026-08-21
> 可信级别：工作区事实已完成一轮确定性复核；实体资产台账和比赛级 E5 闭环仍未完成。
> 复核原则：路径存在、工具可调用、云端结果、真实串口和实体行为是不同层级，不互相替代。

## 1. 已确认的方向决定

- `CURRENT_VERIFIED`：比赛能力不允许使用软件仿真设备代替真实开发板。
- `CURRENT_VERIFIED`：产品 Agent 同时支持用户指令和主动自治。
- `CURRENT_VERIFIED`：AIoT 是产品 Agent 的能力域之一，不是产品全部。
- `CURRENT_VERIFIED`：本书供 Codex、开发 Harness 和两名开发者使用，不是产品 Agent 的巨型提示词。
- `CURRENT_VERIFIED`：产品 Agent 不应因过严提示词被降级为固定流程机，应保留深度推理与重规划能力。
- `CURRENT_VERIFIED`：旧《AIoT Agent 功能设计稿》只作为设计素材；本书及 `model/` 是开发期单一事实入口。

## 2. 2026-08-19 工作区复核结果

### 2.1 仓库与工程边界

- `CURRENT_VERIFIED`：`E:/develop/xingshan/jiebangguashuai` 是独立 Git 仓库，也是本书所在仓库。
- `CURRENT_VERIFIED`：`E:/develop/xingshan/fbb_ws63` 是独立 Git 仓库。
- `CURRENT_VERIFIED`：当前执行 `git -C E:/develop/xingshan rev-parse --show-toplevel` 返回 not-a-repository，表明该路径当前不是 Git 仓库。该探测与旧 `TOOLCHAIN_REPORT.md` 中“工作区是 Git 根”的历史记录冲突；按第 06 章冲突优先级采用当前探测结果，但保留旧记录作为可能描述当时状态的历史证据，不直接判定其原始记录错误。
- `CURRENT_VERIFIED`：`SmartHomeAgent/` 与 `Harmony/SmartHomeCentral2/` 路径存在，但当前不属于可发现的 Git 根。
- `CURRENT_VERIFIED`：WS63 构建入口位于 `fbb_ws63/src/build.py`；智慧家居相关源码路径存在。

### 2.2 工程工具与证据

- `CURRENT_VERIFIED`：存在 WS63 构建脚本 `build_firmware_matrix.ps1`、SDK 构建入口和历史构建日志；这证明构建工具链与成功历史存在，不等于当前提交已重新构建通过。
- `CURRENT_VERIFIED`：存在 CLI 烧录工具 `tools/BurnToolCmd/BurnToolCmd.exe`；历史日志 `fbb_ws63/dark_hunter_burn_com3.log` 记录过 `Burned successfully.`。该记录不证明当前固件已烧入当前板卡。
- `CURRENT_VERIFIED`：存在在线串口工具 `tools/serial/read_serial.py` 与 `wait_serial.py`。`artifacts/serial/ws63-test-console.txt` 记录了 COM15、115200 波特率的一次真实采集：1500 条 `YOCC_DATA` 在约 29.98 秒内到达，频率约 50 Hz。
- `CURRENT_VERIFIED`：IoTDA 状态、影子和命令审计/采集工具存在；`get_device_status`、`get_shadow` 可轻封装，`send_command` 必须保留高风险授权门。
- `CURRENT_VERIFIED`：工作区存在历史 IoTDA 在线、命令受理和影子回读证据；这些证据来自旧软件设备/孪生链路，不得作为真实开发板比赛闭环或 E5 证据。
- `CURRENT_VERIFIED`：`wait_online` 与 `wait_property` 尚无独立、带轮询和超时语义的正式工具契约。
- `CURRENT_VERIFIED`：本机 CodeArts CLI 版本为 `26.8.8`，`codearts run --help` 已确认支持 `--format json`。
- `CURRENT_VERIFIED`：本轮隔离写入探测确认当前认证前置条件未就绪；探测未产生目标文件修改，而且 CLI 在报告认证失败时返回退出码 0。认证事实不包含任何凭据值。
- `CURRENT_REPORTED`：历史开发陈述报告 CodeArts 曾真实修改文件并产生独立 Git Diff，但本轮受认证状态阻塞，未复核当前写入能力；不得把历史成功解释为当前可用。
- `PARTIAL`：CodeArts Adapter 的契约和本地相关资产存在，CLI 入口已核验，但认证、实际写入、Diff、Build/Test 与后续实体验证尚未形成当前完整闭环。

### 2.3 证据解释

上述事实只证明各自对应层级：

```text
文件存在 ≠ 工具成功运行
工具成功运行 ≠ 任务目标成功
Build 成功 ≠ Flash 成功
Flash 成功 ≠ 正确板卡运行正确固件
IoTDA accepted ≠ 实体动作完成
串口有数据 ≠ 比赛场景 E5 完成
```

## 3. 已发现的方向冲突

根目录旧文档和部分运行资产把多台 MQTT 软件设备孪生描述为真实云设备主线。这与老师明确提出的“全部实体开发板、不要仿真”不一致。

处理决定：

- 旧文档和旧代码暂不删除；
- 可复用其协议、UI、验证器和工程工具；
- 软件设备数据必须标明来源，不能混入实体设备事实；
- 它们不再具有比赛验收权威，不能产生 E5 结论。

## 4. 当前未知项

- 实际拥有多少块 WS63 开发板，以及每块板的型号、唯一编号、角色和健康状态；
- COM15 对应哪一块物理板、其固件版本和接线；
- 实际传感器、执行器、供电与接线清单；
- 智慧家居星闪真机链路当前是否已跑通；
- WS63 真实板是否已使用真实凭据接入 IoTDA；
- OpenHarmony 真机安装、运行和控制状态；
- CodeArts 项目、CLI 版本、认证状态、流水线和实体执行节点；
- 两名开发者的技术主责；
- 比赛截止时间与阶段里程碑。

## 5. 下一批必须完成的工作

1. 实物逐板编号、拍照并把 COM15 映射到 `physical_device_id`；
2. 填写 `model/physical-devices.yaml`，记录板卡、外设、接线和证据来源；
3. 在当前提交上重跑 Build → Flash → Serial，并绑定产物 SHA256、板号和日志；
4. 实现 `wait_online`、`wait_property`，并区分软件设备与真实板设备；
5. 明确第一个 E5 最小实体闭环；
6. 建立首个正式任务包和两人责任表；
7. 恢复 CodeArts 认证引用后，在隔离仓库复核实际写入、Diff 与 Build/Test，再按证据逐项提升 Adapter 状态。

## 6. 2026-08-21 WS63 实板增量

- `CURRENT_VERIFIED / E2`：A01 设备配置在 COM3 识别到 CH340K，并完成 YOCC 基线 Build → 用户确认 → BurnTool → RESET → `YOCC_BOOT`。
- `CURRENT_VERIFIED`：板载 CH340K 的 DTR/RTS 未连接 `POWER_ON_C`；控制线脉冲实测不能复位，当前必须人工 RESET。
- `CURRENT_VERIFIED / E1`：仓库已包含 smart-light 固件、SDK overlay、统一工作流、构建隔离校验和无硬件测试入口。
- `PARTIAL`：实板已观察到 smart-light RGB 自检并捕获 `SMART_LIGHT_BOOT`，但该次烧录包同时残留 YOCC 对象；它不能证明独立 PIR/光敏/RGB 闭环完成。
- `CURRENT_VERIFIED / E1`：修正后的固件已重建，链接 map 包含 smart-light 且不含 YOCC，尚未烧录。
- 详细状态、实现和下一完成门见 `18_WS63_Phase1阶段状态.md`；工程问题复盘见 `../tools/ws63/RETROSPECTIVE.md`。
