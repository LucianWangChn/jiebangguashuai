# 17 Memory、Event 与 Replanner 规范

## 1. Memory 的定位

Memory 是供检索和决策使用的结构化、可追溯信息，不等于聊天历史，也不是 System Model 的替代品。聊天可以成为候选来源，但未经提取、分类、去重和可信度评估，不能直接成为长期事实。

## 2. 四层 Memory

### Working Memory

当前会话、当前任务图、短期设备状态和待确认假设。生命周期短，任务结束后只保留必要摘要和证据引用。

### Episodic Memory

发生过的用户指令、环境事件、执行、失败、恢复和结果。按事件保存时间、参与对象、因果链与证据。

### Project-Semantic Memory

稳定的项目知识、接口解释、故障模式和已接受决策。与 System Model、契约和 ADR 建立引用，不复制易变事实。

### Preference Memory

用户明确表达或经多次行为确认的偏好。必须记录主体、场景、作用域、有效期、来源和置信度；不能把一次临时命令泛化为永久偏好。

## 3. 写入管线

```text
extract
→ classify
→ dedupe
→ confidence
→ privacy / retention check
→ store
→ retrieve
→ use with provenance and freshness
```

推荐记录：

```yaml
memory_item:
  id: mem-...
  layer: working | episodic | project_semantic | preference
  subject_ref: "..."
  content: {}
  provenance: {}
  confidence: 0.0
  scope: "task | room | user | project"
  retention:
    expires_at: "..."
    deletion_policy: "..."
  privacy: public | internal | sensitive_reference
  supersedes: []
```

规则：

- 凭据和密钥不进入 Memory；
- 冲突项不能简单取“最大并集”，应保留来源并按事实优先级解决；
- 低置信偏好只可用于建议，不可自动执行高风险动作；
- 检索结果必须携带 provenance/freshness，过期后回查真实状态；
- 删除、过期和用户撤回必须可执行。

## 4. Event Bus Envelope

```yaml
event:
  event_id: evt-...
  type: user.intent | device.heartbeat | sensor.raw | sensor.semantic | device.state | engineering.failure
  source_ref: "..."
  subject_ref: "..."
  occurred_at: "..."
  received_at: "..."
  sequence: 0
  payload: {}
  quality:
    confidence: 1.0
    freshness: "PT1S"
  correlation_id: "..."
  causation_id: "..."
  dedupe_key: "..."
  provenance: {}
```

Event Bus 必须支持去重、顺序/乱序说明、背压、保留策略和可观测性。事件只描述发生的事实或候选事实，不直接授予动作权限。

## 5. 高频遥测规则

真实串口已经观测到 `YOCC_DATA` 约 50 Hz。此类数据必须经过确定性数据面，而不是每条唤醒 LLM：

```text
Raw telemetry
→ parse / validate
→ deterministic filter
→ debounce / window / aggregate
→ threshold or state transition
→ semantic event
→ Event Bus
→ deterministic rule or Agent wake
```

必须规定采样率、窗口、迟滞、去抖、冷却、缺失值和异常值策略。只有需要语义判断、跨目标权衡或非确定性规划的事件才唤醒 Agent。安全联锁、硬实时控制和高频闭环必须留在固件或确定性规则层。

## 6. Heartbeat 与 Freshness

Heartbeat 用于判断设备、链路和数据是否仍可信，不等于询问 LLM。每个连接或设备应定义：

- expected interval；
- tolerated jitter；
- stale threshold；
- offline threshold；
- recovery handshake；
- 恢复后需要重读的状态；
- 降级和通知策略。

状态建议：

```text
HEALTHY → SUSPECT → STALE → OFFLINE → RECOVERING → HEALTHY
```

恢复上线不能立即沿用断线前状态；必须重新握手、回读关键属性并更新 freshness。

## 7. Failure Taxonomy

稳定错误类型至少包括：

- `INVALID_INPUT`：输入不满足 Schema；
- `PERMISSION_DENIED`：未授权或授权过期；
- `PRECONDITION_FAILED`：Binding、设备、工作树或环境不满足；
- `TRANSIENT_TRANSPORT`：临时网络/串口传输故障；
- `TIMEOUT`：有界等待超时；
- `TOOL_FAILURE`：工具自身失败；
- `CONTRACT_MISMATCH`：跨层接口或 Schema 不一致；
- `VERIFICATION_FAILED`：动作执行但目标条件未满足；
- `PHYSICAL_MISMATCH`：板卡、接线、固件或实体行为不符；
- `STALE_CONTEXT`：依赖事实过期；
- `UNSAFE_TO_CONTINUE`：继续可能造成不可接受副作用。

## 8. Failure Router 与 Replanner

```text
Failure
→ classify
→ collect evidence
→ decide retry / replan / degrade / rollback / escalate
→ permission recheck
→ execute recovery
→ verify recovery
→ checkpoint and trace
```

动作语义：

- **retry**：同一方案在明确可重试条件下有限重试；
- **replan**：改变路径、工具或任务图，但不改变用户目标和安全边界；
- **degrade**：进入明确、可解释的低能力安全模式；
- **rollback**：恢复到冻结的代码、固件、配置或设备状态；
- **escalate**：请求用户或开发者提供权限、实物操作或决策。

## 9. 禁止无限重试

每个 Retry Policy 必须包含最大次数、总时间、退避、幂等性、停止条件和升级路径。以下情况默认不重试：

- 权限拒绝；
- Schema/契约错误；
- 目标板身份不明；
- 非幂等动作结果未知；
- 连续验证失败且没有新信息；
- `UNSAFE_TO_CONTINUE`。

重规划和恢复动作仍须经过原有权限门和 verifier；不能用“故障恢复”作为绕过确认、写入范围或 E5 证据的理由。

## 10. 可观测性与学习闭环

每次事件到动作的链路必须能通过 `correlation_id` 关联触发、计划节点、权限、工具、证据和最终状态。完成或失败后只把可复用、已分类的信息写入相应 Memory，并在必要时更新 System Model、Tool Registry、故障知识和测试；不得把 Agent 的自述当作学习证据。
