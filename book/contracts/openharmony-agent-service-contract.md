# OpenHarmony — Product Agent Service Contract v0.1-draft1

> 状态：**DRAFT**。Cangjie Product Agent HTTP 与 Harmony 客户端已有 E1 软件实现，
> 且客户端已通过 ArkTS/HAP 构建；尚未完成签名安装、真机互操作和运行时错误恢复验证，
> 因此本契约仍未冻结为 RC。
> 正式产品主链路只能是 `OpenHarmony ↔ Product Agent ↔ Gateway ↔ IoTDA/设备`。
> OpenHarmony 不得持有 Gateway URL、Gateway Token、IoTDA/MQTT 凭据，也不得提交 Gateway 原始 Command。

## 1. 职责边界

OpenHarmony 负责用户交互、展示、授权和任务恢复。Product Agent 负责理解文本、规划、策略、Tool 调用、失败处理、幂等和结果回读。Gateway 负责设备状态、协议转换、命令接纳、ACK 与回读。

HTTP Handler 只能调用 Product Agent Application；不得把请求透明转发为 Gateway 命令。

## 2. HTTP MVP

动态路径模板在当前仓颉 HTTP Server 上尚无仓库内证据，因此 MVP 使用固定路径和 query 参数。

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/health` | Agent 服务健康，不泄露 Gateway 凭据 |
| `POST` | `/api/v1/requests` | 提交自然语言请求 |
| `POST` | `/api/v1/authorizations` | 对需要实体动作的请求授权或拒绝 |
| `GET` | `/api/v1/tasks?request_id=...` | 查询可恢复的任务状态 |
| `GET` | `/api/v1/snapshot?device_id=...` | 经 Agent Adapter 获取最新设备快照 |

事件通道在核心调用链验证后另行版本化；Harmony MVP 轮询 Task 与 Snapshot。

## 3. AgentRequest

```json
{
  "request_id": "ui-001",
  "device_id": "room_node_01",
  "principal": "harmony-user",
  "text": "开灯"
}
```

只允许上述四个字段。缺失字段、空字符串、未知字段或 Gateway Command 形状返回 `400 INVALID_REQUEST`。

## 4. AuthorizationDecision

```json
{
  "request_id": "ui-001",
  "approved": true,
  "principal": "harmony-user"
}
```

- 读取请求可以直接执行。
- 可能触发实体动作的请求必须先进入 `PENDING_AUTHORIZATION`。
- 未授权、拒绝或授权主体不匹配时，Gateway 命令 POST 次数必须为 0。
- 授权不能代替 Gateway `control_owner=agent` 准入检查。

## 5. TaskRecord

```json
{
  "request_id": "ui-001",
  "device_id": "room_node_01",
  "status": "PENDING_AUTHORIZATION",
  "detail": "authorization required",
  "outcome": null,
  "snapshot": null
}
```

允许状态：

- `PENDING_AUTHORIZATION`
- `RUNNING`
- `SUCCESS`
- `FAILED`
- `UNKNOWN`
- `NEEDS_INPUT`
- `DENIED`

Product Agent 必须保守映射不确定性。POST 已可能到达下游但结果不可确认时使用 `UNKNOWN`，Harmony 随后以相同 `request_id` 查询 Task，不得自动创建新请求。

## 6. 幂等

TaskStore 在进入 Planner 前占用 `request_id`：

- 同 ID、同请求且 RUNNING：返回当前记录，不重复执行；
- 同 ID、同请求且已结束：返回缓存记录；
- 同 ID、不同请求：返回 `409 REQUEST_ID_CONFLICT`；
- 重复 AuthorizationDecision 必须幂等；
- 一个 Product Agent 请求最多启动一次 Planner/Tool 执行。

## 7. 执行链不变量

执行必须经过：

```text
AgentRequest
→ ContextPlanner / TaskPlanner
→ Policy 与授权
→ ToolRegistry
→ RealGatewayAdapter
→ Gateway
→ 状态回读
→ TaskRecord
```

禁止：

- HTTP Handler 直接拼接 Gateway URL；
- HTTP Handler 直接构造 Device Contract Command；
- Harmony 选择 Gateway endpoint 或提供 Gateway Token；
- 使用 Python 内存模型替代正式 Cangjie 服务；
- 用测试直接注入 snapshot/event 冒充运行时链路。

## 8. Snapshot

`GET /api/v1/snapshot` 返回带 profile/schema_version 的异构快照。灯光与环境节点必须按 Schema 分流。Gateway 标记为 `STALE/OFFLINE` 时，Agent 不得把其值作为当前事实。

## 9. 认证与部署

- `JBG_AGENT_API_TOKEN` 与 `GATEWAY_API_TOKEN` 必须分离；
- 除 `/health` 外，接口要求 `Authorization: Bearer <Agent token>`；
- 默认绑定 `127.0.0.1`；
- 真机接入地址由部署配置提供，不能把 `127.0.0.1` 硬编码为电脑 Agent；
- 请求体、Header 和日志不得记录 Token。

## 10. 协议状态

从 DRAFT 升为 RC 前必须同时满足：

1. 正式 Cangjie `--serve` 入口存在并完成构建；
2. 黑盒测试证明请求经过 Planner/Policy/Tool/RealGatewayAdapter；
3. 未授权请求、错误 Token 与冲突 request_id 均不触发 Gateway 命令；
4. 相同 request_id 重试不重复执行；
5. Harmony Client 与本契约的路径、字段和状态完全一致；
6. Interface Registry 不再记录 `agent_service_implementation: NOT_IMPLEMENTED`；
7. 受控部署配置能注入 Agent 地址与独立 Token，且不向 Harmony 暴露 Gateway 凭据；
8. 至少一次签名安装后的真实客户端互操作覆盖 4xx、5xx/超时、同 ID 恢复和重启恢复。
