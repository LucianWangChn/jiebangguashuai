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

## 6. Checkpoint、Retry 与 Resume

Checkpoint 至少保存：

- graph/node ID 与状态；
- 已确认事实及 freshness；
- 工具调用和脱敏输出引用；
- 已授予权限的范围与有效期；
- Git revision、工作树 Diff 或运行时设备状态；
- 下一步、失败原因和恢复前置条件。

Resume 必须重验易变前置条件，不可直接沿用旧在线状态、旧 Git Diff 或旧权限。Retry 只用于明确可重试错误，必须有次数上限、退避、幂等性判断和停止条件；参数/契约错误、安全拒绝和实体不匹配不得盲目重试。

## 7. 动态计划与不可绕过约束

计划允许因新证据、工具失败、用户修正或环境变化增删节点。重规划必须保留目标、已确认事实、权限记录和失败证据，同时重新评估受影响的依赖。下列约束始终不可被“自主性”覆盖：

- 用户明确指定的目标和参数；
- 真实硬件与 E5 完成定义；
- 写入范围和公共契约；
- 风险授权与二次确认；
- 独立验证和证据留存；
- 凭据和隐私边界。
