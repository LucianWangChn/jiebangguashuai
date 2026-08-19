# 15 Agent Kernel 与 Context Planning

> 本章定义产品 Agent 与工程演化 Harness 可共享的规划内核契约，但不把二者的权限、工具和目标混为一谈。

## 1. Kernel 的职责与边界

Agent Kernel 负责接收触发、构建最小上下文、识别信息缺口、形成任务图、推进状态、保存检查点、处理反馈并触发重规划。它必须保留充分推理空间，不用巨型提示词预先穷举全部行为。

Kernel 不得：

- 绕过权限门、验证器或真实硬件原则；
- 把开发 Harness 的 Git/构建流程当作产品 Agent 的日常运行流程；
- 把产品 Agent 的家居控制权限自动扩展为代码、烧录或云资源权限；
- 因计划已生成而拒绝吸收新证据和重规划。

## 2. 四阶段规划

```text
Trigger
→ Bootstrap Context
→ Context Planner：还缺什么信息？
→ Targeted Retrieval：只取必要切片
→ Task Planner：怎样完成且怎样证明完成？
→ Task Graph Runtime
```

Context Planner 和 Task Planner 必须分离。前者决定需要读取哪些事实，后者基于已取得的事实形成行动。检索应按需扩展，避免把整个仓库、全部聊天或全部遥测塞入上下文。

## 3. BootstrapContext 契约

```yaml
bootstrap_context:
  schema_version: "1.0"
  context_id: ctx-...
  generated_at: "ISO-8601"
  actor:
    kind: product_agent | development_harness
    identity_ref: "..."
  trigger:
    kind: user_intent | heartbeat | physical_event | requirement | failure | capability_gap
    source_ref: "..."
    payload_summary: "..."
  workspace:
    root: "..."
    handbook_ref: "..."
  repositories:
    - repo_ref: "..."
      vcs_root: "..."
      revision: "..."
      dirty: true
  active_task:
    task_id: "..."
    objective: "..."
    allowed_write_scope: []
  rules:
    charter_refs: []
    contract_refs: []
    adr_refs: []
  permission:
    granted_scopes: []
    pending_scopes: []
  system_summary:
    relevant_objects: []
    known_unknowns: []
    stale_facts: []
  available_tools: []
  available_skills: []
  provenance: {}
```

Bootstrap Context 是启动快照，不是完整事实副本。敏感值只能以 secret reference 出现。若仓库边界、当前任务或 actor 类型未知，必须先解决这些阻塞项。

## 4. Context Planner 与 Targeted Retrieval

Context Planner 输出：

```yaml
context_request:
  question: "完成目标还缺什么事实？"
  required_facts:
    - id: fact.physical_target
      query: "目标逻辑设备绑定哪块实体板？"
      sources_allowed: [system_model, physical_inventory, live_probe]
      freshness_required: LIVE
      required: true
  retrieval_budget:
    max_files: 20
    max_depth: 3
  stop_condition: "所有安全、执行和验证前置事实已具备"
```

检索顺序默认遵循“模型切片 → 契约 → 相关代码 → 运行时查询 → 实物确认”。发现冲突、陈旧状态或缺失 Binding 时，返回 Context Planner，而不是让 Task Planner 猜测。

## 5. Task Graph Schema

```yaml
task_graph:
  schema_version: "1.0"
  graph_id: tg-...
  objective: "..."
  success_condition: "..."
  nodes:
    - id: inspect
      action:
        kind: tool | skill | reasoning | user_input
        ref: workspace.inspect
        input: {}
      depends_on: []
      status: PENDING
      risk: R0
      permission_scope: null
      timeout: PT60S
      retry_policy:
        max_attempts: 1
        backoff: NONE
      success_condition: "..."
      verifier_ref: verifier.inspect_result
      checkpoint: true
      on_failure: replan
  outputs: []
  provenance: {}
```

节点状态限定为：

```text
PENDING
RUNNING
WAITING_PERMISSION
WAITING_USER
SUCCESS
FAILED
SKIPPED
CANCELLED
```

状态转换必须记录时间、输入摘要、输出引用、错误类型和证据。只有 verifier 满足 `success_condition` 才能进入 `SUCCESS`；工具退出码为 0 不是充分条件。

## 6. 状态命名空间与禁止混用

本项目同时存在四类状态。它们描述不同对象，不得跨命名空间比较、复制或自动升级：

| 命名空间 | 状态对象 | 权威定义 |
|---|---|---|
| `project_task.*` | 可交付项目任务的研发与发布阶段 | 第 10 章 |
| `task_node.*` | 一次 Task Graph 中单个执行节点 | 本章第 5 节 |
| `verification.*` | 一次现实动作从请求到实体确认的进度 | 第 08 章 |
| `fact_status.*` | System Model 事实的可信度与成熟度 | 第 06 章 |

特别地：

```text
task_node.SUCCESS
≠ verification.PHYSICALLY_VERIFIED
≠ project_task.HARDWARE_VERIFIED
≠ fact_status.CURRENT_VERIFIED
```

`task_node.SUCCESS` 只表示该节点自己的 verifier 满足其 `success_condition`。项目任务只有在完成定义要求的全部证据门成立后才能进入 `project_task.HARDWARE_VERIFIED`；核心比赛能力通常还必须取得 E5 实体证据。事实状态只说明某项事实如何被核验，不能证明整个任务或动作完成。实现和日志必须保存完整命名空间，禁止只写无归属的 `SUCCESS`、`VERIFIED` 或 `UNKNOWN`。

## 7. 产品 Agent 到开发 Harness 的工程委托

产品 Agent 可以发现 capability gap、理解工程需求并形成跨仓库计划，但不得因此直接获得 shell、Git、构建、烧录、云资源或代码修改权限。正式委托链为：

```text
Product Agent
→ 发现 capability gap / engineering need
→ 创建 EngineeringTask Proposal
→ 用户按风险和写入范围授权
→ Development Harness / Engineering Executor
→ engineering.* / workspace.* / coding.*
→ Evidence Bundle + EngineeringResult
→ 返回 Product Agent
→ 经校验更新 System Model
```

委托请求的最小机器契约为：

```yaml
engineering_task:
  schema_version: "1.0"
  task_id: eng-...
  requested_by: product_agent
  trigger_ref: "..."
  objective: "..."
  capability_gap: "..."
  affected_bindings: []
  allowed_repositories: []
  allowed_write_scope: []
  requested_permissions: []
  risk: R4
  success_condition: "..."
  required_evidence: []
  project_task_ref: project_task.TASK-...
  provenance: {}
```

执行端必须返回：

```yaml
engineering_result:
  schema_version: "1.0"
  task_id: eng-...
  project_task_status: CODE_COMPLETE | HARDWARE_VERIFYING | HARDWARE_VERIFIED | BLOCKED
  revisions: []
  artifacts: []
  evidence_refs: []
  proposed_system_model_changes: []
  limitations: []
```

规则：

1. Proposal 不是执行授权；授权必须绑定目标仓库、写入范围、风险动作和有效期。
2. Development Harness 只执行获授权范围，并继续遵守第 08、10、11、16 章的权限和证据门。
3. 产品 Agent 只能接收脱敏结果和证据引用，不能借委托取得底层执行器句柄或凭据。
4. System Model 只根据独立 verifier 和 Evidence 更新；工程端自述成功不能直接升级能力状态。
5. 失败、阻塞和部分完成也必须返回已产生的 revision、证据、限制与安全恢复点。

## 8. Checkpoint、Retry 与 Resume

Checkpoint 至少保存：

- graph/node ID 与状态；
- 已确认事实及 freshness；
- 工具调用和脱敏输出引用；
- 已授予权限的范围与有效期；
- Git revision、工作树 Diff 或运行时设备状态；
- 下一步、失败原因和恢复前置条件。

Resume 必须重验易变前置条件，不可直接沿用旧在线状态、旧 Git Diff 或旧权限。Retry 只用于明确可重试错误，必须有次数上限、退避、幂等性判断和停止条件；参数/契约错误、安全拒绝和实体不匹配不得盲目重试。

## 9. 动态计划与不可绕过约束

计划允许因新证据、工具失败、用户修正或环境变化增删节点。重规划必须保留目标、已确认事实、权限记录和失败证据，同时重新评估受影响的依赖。下列约束始终不可被“自主性”覆盖：

- 用户明确指定的目标和参数；
- 真实硬件与 E5 完成定义；
- 写入范围和公共契约；
- 风险授权与二次确认；
- 独立验证和证据留存；
- 凭据和隐私边界。
