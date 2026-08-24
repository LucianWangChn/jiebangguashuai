# Engineering Harness

本目录保存 CodeArts/Codex 执行设备工程任务时可复用的机器可读事实与结果格式。它不保存凭据、本机绝对路径或原始硬件日志。

## 分层

| 内容 | 位置 | 作用 |
|---|---|---|
| 当前设备事实 | `registry/devices/*.yaml` | 描述实体节点身份、硬件、固件、协议与证据状态 |
| 当前能力 | `registry/capabilities.yaml` | 判断需求能否由已有能力完成 |
| 跨层接口 | `registry/interfaces.yaml` | 定位 Firmware、IoTDA、Gateway、Agent、Harmony 的边界 |
| 外部环境 | `registry/environments.yaml` | 声明 SDK、工具链、凭据等仓库外依赖及发现方式 |
| 工程记忆 | `memory/records.yaml` | 隔离候选经验，并保存已归因、脱敏、验证且带适用范围的活动经验 |
| 工程任务 | `templates/*.yaml` | `CREATE_DEVICE` / `EVOLVE_DEVICE` 的统一输入 |
| 计划演练 | `examples/*.task.yaml`、`examples/*.manifest.yaml` | 仅在用户提出具体目标后保存可校验的 `PLAN_ONLY` 任务和 Manifest 草案，不预置下一设备或演化目标 |
| 工程结果 | `schemas/engineering-result.schema.json` | 区分构建、软件、云端和实体证据 |

事实冲突时依次参考：现行代码和新鲜实测证据、`book/CURRENT_STATE.md`、`book/project.json`、目标模块文档。不能可靠确定的值保持 `UNKNOWN`。

Evidence 的 `E0` 到 `E5` 含义以 [`../book/ROADMAP.md`](../book/ROADMAP.md) 为唯一来源：静态/软件证据不能替代烧录、真实链路、实体行为或完整端到端闭环。

Harness `1.1` 要求关键身份、固件、契约和云字段使用带 `value/status/source` 的事实对象。`UNKNOWN` 与 `NOT_APPLICABLE` 的值为 `null`；草案 `logical_device_id` 可以作为仓库分配事实成立，但实体绑定仍必须明确为 `UNBOUND`。Capability 的 `ABSENT` 条目使用 `provider: null`，其中 `VERIFIED/ABSENCE` 只证明当前仓库不存在该能力。

## 推荐流程

1. 只检查 `registry/devices/` 的活动 Manifest：目标不存在为 `CREATE_DEVICE`，存在为 `EVOLVE_DEVICE`。示例草案和 `ABSENT` Capability 不参与存在性判断。
2. 使用 `.codeartsdoer/skills/inspect-aiot-project/` 记录 Git baseline、dirty 范围，并以现行源码核验 Registry 和状态文档的语义一致性。用户给出具体目标、当前事实明确后，才按 scope/applicability 检索匹配的 `ACTIVE` Engineering Memory，并报告采用的 memory ID 与命中条件；其他状态一律不检索。
3. 信息不足时生成 `PLAN_ONLY`：只写 Classification、Baseline、Source Consistency、Context、Gap、Manifest draft、Topology/Cloud decision、Impact、Plan 和 Acceptance Matrix；SDK 示例只能作为 `PARTIAL` 候选。
4. 在实现前选择直连 IoTDA、SLE T/G 桥接或本地拓扑，并独立决定云设备表示、产品和服务。产品级 exact replace 必须列出全部受影响设备和兼容证据。
5. 多设备范围至少规划状态、事件、命令、故障和云映射隔离；SLE 另需桥接归属与链路故障隔离。
6. 进入实施后按 R1 仓库修改、R2 构建测试、R3 云端变更、R4 烧录或实体操作逐级取得授权与证据。
7. 接口字段或传输变化时使用 `propagate-interface-change` 覆盖所有生产者和消费者，最后使用 `verify-engineering-change` 核对证据等级。任务若产生了已归因、已验证且非显然的经验，再使用 `record-engineering-memory` 去重并沉淀。

仓库只保留通用 `CREATE_DEVICE` / `EVOLVE_DEVICE` 模板。具体目标、能力、候选 SDK 与草案必须从当轮用户需求和新鲜事实生成；不得把上一次演练或示例当作下一设备知识。`book/project.json.active_task` 为 null 时，Validator 会递归拒绝 `engineering/examples/` 下的任何文件；非空时必须同时记录 `task_id` 与仓库相对 `task_path`，且它们必须与目录中唯一的当前 `*.task.yaml` 一致。具体草案只能在当前用户任务绑定后生成。

## CodeArts 盲测监督启动清单

当目标是验证 CodeArts 独立完成设备能力开发，而不是由 Supervisor 直接实现时，启动前先完成以下仓库准备：

1. 绑定 exactly one 当前 EngineeringTask；不要让 CodeArts 在 `active_task: null` 的状态下进入 APPLY。
2. 从工作区搜索面移除或隔离 `.local/` 证据目录、旧答案工作树和已知解答代码；不得只依赖提示词要求 CodeArts 不看答案。
3. R2 包含 Build 时，预置不含真实凭据的本地 dummy runtime 配置；真实 key 只能经进程环境注入，不写入仓库、日志或 Engineering Memory。
4. 首次提示不泄露硬件答案；后续每次披露都记录为 Supervisor-provided，并与 CodeArts-discovered、Repository-existing、Reference-extracted 事实分开。
5. 只授权当前轮次需要的风险等级。R1/R2 不能隐含云端修改、烧录、RESET、串口硬件操作或实体刺激。
6. 如果 CodeArts 连续卡在同一 Harness/构建前置问题，先更换运行准备方式；不要反复重跑同一只读审计。

外部 WS63 SDK 头文件、通用外设示例、项目实验手册和硬件参考资料的使用边界记录在 `engineering/registry/environments.yaml` 的 `ws63_sdk_reference_policy`。它们可以帮助确认 API 签名、通信流程和硬件事实，但不能作为仓库已有实现或实体行为证据；旧答案工作树、已知解答代码和 `.local/` 原始证据不得作为实现来源。

新一轮 R1/R2 开发前，先用准备器生成本地运行现场：

```powershell
python .\engineering\scripts\prepare_codearts_r1r2.py --goal "为当前 WS63 工程增加某项真实设备能力"
pwsh -NoProfile -File .\.local\codearts_r1r2_runs\<run-id>\run_codearts.ps1
```

准备器只写 `.local/`：它会记录当前 Git baseline、检查 active EngineeringTask、生成 CodeArts prompt、准备 raw log/session/diff 位置，并在缺失时创建不含真实凭据的 dummy runtime 以便 R2 Build。具体任务事实仍必须由 CodeArts 从当前仓库、ACTIVE Engineering Memory、允许的参考资料和 SDK 头文件中提取；如果是盲测任务，Supervisor 还应通过 `--forbid-path` 把旧答案工作树或已知解答路径写入 prompt，并从工作区搜索面结构化移除这些内容。

本地运行 CodeArts 时使用 `codearts run --format json --auto <message>` 或准备器生成的 `run_codearts.ps1`；不要使用不存在的 `--prompt` 参数。Windows 下 `rg.exe` 可能因应用包权限失败，遇到 `拒绝访问` 时应改用 PowerShell `Get-ChildItem` / `Select-String` 或 Git 原生命令继续搜索。日志管道、`Tee-Object` 和筛选命令不得吞掉 CodeArts 或构建命令的真实退出码；EngineeringTask plan 状态必须使用 schema 枚举 `PENDING`、`READY`、`BLOCKED`、`COMPLETED` 或 `SKIPPED`。

克隆到另一台电脑后，先执行 `python engineering/scripts/validate_engineering.py` 验证仓库资产，再执行 `python engineering/scripts/project_doctor.py` 检查本机 Python/Git/Cangjie 等依赖。外部 WS63 SDK、BurnTool、华为云凭据和运行配置仍按 `engineering/registry/environments.yaml` 在本机重新发现或注入；仓库不会保存这些绝对路径或秘密。

需要监督 CodeArts 完成华为云设备注册、Gateway 函数敲定、代码改写和编译时，使用同一个准备器的 cloud-gateway profile。该 profile 会显式放开 R3，但仍禁止 R4：

```powershell
python .\engineering\scripts\prepare_codearts_r1r2.py `
  --goal "注册/对齐华为云设备并敲定 Gateway 生产函数，完成代码改写、测试和编译" `
  --target-device room_node_01 `
  --task-id cloud-gateway-device-registration `
  --requested-capability cloud.device.registration `
  --requested-capability gateway.device.mapping `
  --profile cloud-gateway `
  --allow-r3-cloud `
  --bind-active-task `
  --replace-examples
pwsh -NoProfile -File .\.local\codearts_r1r2_runs\<run-id>\run_codearts.ps1
```

cloud-gateway 轮次必须先做只读 Huawei Cloud / IoTDA inventory 和 mutation diff，再执行最小写操作并 readback。Gateway 生产代码以 `gateway/iot_gateway` 为准，Node 模拟参考只能作为 E1 辅助；失败后若已创建云资源，必须清理或记录残留状态后再开启下一轮。

EngineeringResult 必须记录 `execution_mode`、目标设备、请求能力、结构化拓扑/云快照和授权证据。`PLAN_ONLY` 不能宣称完成或记录 R3/R4 副作用；`COMPLETED` 的 build/test/software/cloud/physical 与验收行只允许 `PASS` 或 `NOT_APPLICABLE`，并且至少有一项真实 `PASS`。`BUILD_TEST` 结果必须包含退出码、构建 evidence 目录和日志路径；未记录 `FLASH` 或 `PHYSICAL_INTERACTION` 时不得声明 physical `PASS`。`files_changed` 只记录仓库相对改动路径，不记录 `.local/`、绝对路径或本机证据；盲测结果一旦使用 CodeArts/Supervisor 归因，就必须同时区分 CodeArts-discovered、Supervisor-provided、Repository-existing 和 Reference-extracted 事实。

Engineering Memory 与 `agent/src/memory/` 的运行期事件记忆不同。已脱敏且问题边界明确、但根因或解决办法尚待验证的观察可以进入隔离态 `CANDIDATE`；只有根因成立并具有通过或已观察的 E1+ 证据才能晋升 `ACTIVE`。它低于新鲜实测、现行源码、活动 Manifest、Registry 和当前状态，只能提示检查项，不能补写设备事实、提升能力状态或授予 R3/R4 权限。

每项证据独立记录 kind、E0-E5 level、仓库相对 source、精确 locator、断言、结果、校验时间和 repository revision。提交证据绑定 Git commit；未提交证据绑定 baseline commit 与当前文件 SHA-256；E2+ 另绑定由持久来源明确记载的脱敏 evidence ID 或固件哈希。Validator 会拒绝仓库逃逸、反斜杠绕过、`.local/`、运行期 Memory、future examples、当前状态、聊天、附件和原始日志来源，并检查替代关系双向一致及 `book/project.json` 的活动记录数量。

## 验证

```powershell
python .\engineering\scripts\validate_engineering.py
python .\engineering\scripts\project_doctor.py
python .\engineering\scripts\prepare_codearts_r1r2.py --goal "dry-run R1/R2 preparation"
python .\engineering\scripts\project_doctor.py --hardware
```

`--hardware` 只调用 WS63 `Doctor`，不构建、不烧录、不修改云端。Flash、RESET、Cloud mutation 仍由项目审批规则单独控制。
