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

EngineeringResult 必须记录 `execution_mode`、目标设备、请求能力、结构化拓扑/云快照和授权证据。`PLAN_ONLY` 不能宣称完成或记录 R3/R4 副作用；`COMPLETED` 的 build/test/software/cloud/physical 与验收行只允许 `PASS` 或 `NOT_APPLICABLE`，并且至少有一项真实 `PASS`。

Engineering Memory 与 `agent/src/memory/` 的运行期事件记忆不同。已脱敏且问题边界明确、但根因或解决办法尚待验证的观察可以进入隔离态 `CANDIDATE`；只有根因成立并具有通过或已观察的 E1+ 证据才能晋升 `ACTIVE`。它低于新鲜实测、现行源码、活动 Manifest、Registry 和当前状态，只能提示检查项，不能补写设备事实、提升能力状态或授予 R3/R4 权限。

每项证据独立记录 kind、E0-E5 level、仓库相对 source、精确 locator、断言、结果、校验时间和 repository revision。提交证据绑定 Git commit；未提交证据绑定 baseline commit 与当前文件 SHA-256；E2+ 另绑定由持久来源明确记载的脱敏 evidence ID 或固件哈希。Validator 会拒绝仓库逃逸、反斜杠绕过、`.local/`、运行期 Memory、future examples、当前状态、聊天、附件和原始日志来源，并检查替代关系双向一致及 `book/project.json` 的活动记录数量。

## 验证

```powershell
python .\engineering\scripts\validate_engineering.py
python .\engineering\scripts\project_doctor.py
python .\engineering\scripts\project_doctor.py --hardware
```

`--hardware` 只调用 WS63 `Doctor`，不构建、不烧录、不修改云端。Flash、RESET、Cloud mutation 仍由项目审批规则单独控制。
