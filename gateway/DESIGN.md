# Gateway Node.js 模拟参考设计

> 状态：**REFERENCE**。本文记录 Node.js 离线模拟参考的设计背景，不是当前实现状态的权威来源。
> 当前主实现是 `iot_gateway/` + `run.ps1`，已接入真实 Huawei IoTDA 和 WS63；最新事实以
> `gateway/README.md`、`book/CURRENT_STATE.md` 与 `hardware/ws63/NOTES.md` 为准。
> 下文出现的“RealGatewayAdapter/真实 IoTDA 属后续任务”、`8080 + WebSocket` 等表述只记录当时的
> Node.js 方案，已被 Python `8787 + HTTP/SSE` 主实现和 Agent `RealGatewayAdapter` 软件基线取代；
> Harmony 与正式接口仍存在冲突，不能据本文判断当前可用性。
> 依据：`book/contracts/DEVICE_CONTRACT.md`（v0.1-rc1，唯一设备语义来源）、
> `hardware/ws63/NOTES.md`（IoTDA 实测结论）、`harmony/entry/src/main/ets/pages/index.ets`
> （页面已冻结的 HTTP/WS 接口约定）。
> 原则（AGENTS.md）：仿真、历史日志、API accepted、Build 成功或 UI 状态不得冒充实体闭环；
> 未实测事实使用 `UNKNOWN`；凭据只进 `.local/`。

---

## 1. 目标与边界

### 1.1 本阶段目标

实现 `project.json` 的 `GATEWAY_MINIMUM_ROUNDTRIP`，`next_gate` 为：

```text
Presence report -> cloud or Gateway decision -> light command -> state readback
```

即：设备真实上报 → Gateway 决策（或云端/Agent 决策）→ 灯命令 → 状态回读，形成闭环。

### 1.2 约束

- **NO_RESET_NO_FLASH**：本阶段不重新烧录、不复位当前板卡（`project.json` 约束）。
- Gateway 必须先能在**无硬件、无云端凭据**下用模拟数据源完整跑通，再替换为真实 IoTDA 数据源。
- Agent（Cangjie）与 Harmony（ArkTS）**不因 Gateway 接入而修改**：Agent 依赖 `DeviceAdapter` 接口，
  Harmony 依赖 HTTP/WS API，二者均已冻结。

### 1.3 不属于本模块

- Agent 决策逻辑（Planner/Tool/FailureRouter 在 `agent/`）。
- 设备固件（`hardware/ws63/firmware/`）。
- 华为云 IoTDA 控制台配置（产品模型校正属于 `hardware/ws63` 后续工作，见 NOTES.md）。

---

## 2. 架构与数据流

```text
                ┌──────────────────────────────────────────────┐
                │                  Gateway                     │
   WS63 设备    │  ┌──────────┐   ┌───────────┐   ┌─────────┐  │   Agent
  (MQTT 1883)──┼─▶│ IoTDA    │──▶│ Contract  │──▶│ HTTP/WS │──┼──▶ (DeviceAdapter)
  / 模拟源     │  │ Adapter  │   │ Translator│   │ Server  │  │   Harmony (页面轮询/WS)
                │  └──────────┘   └───────────┘   └─────────┘  │
                └──────────────────────────────────────────────┘
```

- **上游（南向）**：`IoTDA Adapter` 订阅设备上报（真实：华为云 IoTDA MQTT；模拟：`SimulatedIoTSource`）。
  两者输出**同一内部事件流**（DeviceState / DeviceEvent / CommandResult），由 `DeviceSource` 接口抽象。
- **中游**：`Contract Translator` 负责双向映射：
  - 南向消息 → Device Contract 数据模型（`DeviceSnapshot` / `ToolExecutionResult` 等）；
  - 北向命令（`Command` JSON）→ 南向 MQTT 载荷 / IoTDA 命令。
- **下游（北向，历史设计）**：`HttpServer` 曾计划暴露 Harmony 的 REST + WebSocket 接口并提供
  `DeviceAdapter` 等价能力。现行正式边界见 `gateway/README.md`：Python Gateway 使用 `8787 + HTTP/SSE`，
  Agent `RealGatewayAdapter` 已完成 E1 软件验证，Harmony 尚未迁移。

### 2.1 决策归属（最小闭环的决策点）

闭环里的"决策"有三个来源，按优先级：

1. **Agent 决策**（目标态）：Harmony 或外部调用方把用户意图发给 Agent，Agent 经 Tool 层调用 Gateway HTTP API。
2. **Gateway 本地规则**（最小闭环兜底）：模拟/真实设备上报 `motion_changed` 且 `is_bright=false` 时，
   Gateway 按契约 AUTO 语义等价物产生 `set_light(ON)` 提议，经 `/autonomy/confirm` 授权后执行。
   —— 这是 Node.js 参考阶段的历史目标；现行 Python 主实现和 Agent 软件接入状态见当前状态文档。
3. **设备本地 AUTO**（`hardware/ws63` 已实现）：设备自身在 AUTO 模式控制灯，Gateway 不干预。

> 注意：Gateway 本地规则**只作为最小闭环的临时决策者**，不得伪装成 Agent 自治。
> 页面显示来源标注为 `gateway_local_rule`；模拟阶段证据只能到 E1，直至指定实板烧录、启动和实体链分别取得更高等级证据。

---

## 3. 冻结的传输边界

### 3.1 设备侧 MQTT（来自 hardware/ws63/NOTES.md 实测）

| 项 | 值 |
|---|---|
| 传输 | `tcp://<hostname>:1883`（设备侧固定 1883，NOTES.md 已实测） |
| 鉴权 | IoTDA 动态密码：**timestamp 作为 HMAC key，device secret 作为 message**（HMAC-SHA256） |
| 上行属性 | `properties/report`：`power`、`presence`（`presence` 仅适配 PIR 当前触发值，不得解释为占用） |
| 上行消息 | `messages/up`：完整 Device Contract state/event/command_result，位于 `content` |
| 下行命令 | `commands`：`set_light`（别名 `switch_control`）、`set_control_mode` |
| 下行消息 | `messages/down`：完整 Device Contract command |
| 命令响应 | `commands/response`：IoTDA 系统命令响应 |

**物模型不一致（必须由 Gateway 显式映射，NOTES.md §契约适配边界）**：

| 语义 | Device Contract | IoTDA 产品模型（现状） |
|---|---|---|
| 灯输出 | `set_light { power: "ON"/"OFF" }` | `smarthome.set_light { brightness: int }` |
| 上报 | `state.actuators.light.reported.power` | `properties/report.power` |

映射规则（本阶段冻结）：
- 北向→南向：`power: ON` → `brightness: 255`；`power: OFF` → `brightness: 0`（IoTDA 物模型补校正前的兼容映射）。
- 南向→北向：`brightness > 0` → `power: ON`；否则 `OFF`。
- 属性上报 `presence` 只透传为 `motion_detected` 的当前值，**Gateway/Agent 不得据此推断占用**。

### 3.2 北向 HTTP API（与 harmony/index.ets 冻结一致，零改动）

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| GET | `/api/v1/devices/{device_id}/snapshot` | — | `DeviceSnapshot` JSON（契约 §15.1） |
| POST | `/api/v1/devices/{device_id}/commands` | `Command` JSON（契约 §9） | `ToolExecutionResult` JSON（契约 §16） |
| POST | `/api/v1/autonomy/confirm` | `{ "request_id": "...", "approved": true/false }` | 200 / 4xx |
| WS | `/api/v1/devices/{device_id}/events` | — | `DeviceEvent` JSON / `autonomy_request` JSON 推送 |

- 命令结果语义（契约 §13.1/§14.2）：5 秒内无 `command_result` → `ToolExecutionResult.status = "UNKNOWN"`，
  `error.code = "RESULT_TIMEOUT"`，不得推断 SUCCESS/FAILED。
- `request_id` 关联：Gateway 维护 `request_id → {command, sent_at, status}` 台账；
  收到南向 `command_result` 后按 `request_id` 回填，供 HTTP 等待者与事件订阅者消费。
- 幂等（契约 §14.1）：同一 `request_id` 同内容 → 返回首次结果；不同内容 → `FAILED / REQUEST_ID_CONFLICT`。

### 3.3 北向 WS API

- 路径：`/api/v1/devices/{device_id}/events`。
- 帧格式（Gateway→客户端）：
  - `DeviceEvent`：契约 §7 的完整 JSON（`type: "event"`）。
  - `autonomy_request`：`{ "kind": "autonomy_request", "request_id": "...", "description": "..." }`
    （页面 `PushMessage` 解析兼容）。
- 重连：客户端断开不阻塞 Gateway；页面已有 3s 轮询兜底（`POLL_INTERVAL_MS`）。

---

## 4. Gateway 内部结构

```text
gateway/
├─ gateway.js           唯一公共入口（node gateway.js [--config .local/gateway.json]）
├─ package.json         依赖声明（本阶段零依赖；接入 IoTDA 后加 mqtt）
├─ DESIGN.md            本文件
├─ internal/
│  ├─ device_source.js      DeviceSource 接口：start/stop/onState/onEvent/onCommandResult/sendCommand
│  ├─ simulated_source.js   模拟 WS63：按契约 AUTO 规则产生 state/event/command_result
│  ├─ iotda_source.js       TODO(真实)：paho/mqtt 客户端 + 动态密码 + 物模型映射
│  ├─ contract.js           Device Contract 数据模型 + 严格解析/序列化（与 agent 语义一致）
│  ├─ translator.js         南向⇄北向双向映射（含 power⇄brightness）
│  ├─ command_ledger.js      request_id 台账：幂等、5s 超时→UNKNOWN、冲突检测
│  ├─ decision.js           Gateway 本地规则（最小闭环兜底，标注 gateway_local_rule）
│  └─ http_server.js        REST + WS（对齐 3.2/3.3）
├─ tests/
│  ├─ contract.test.js      契约模型往返 + 严格性（对应 agent 自检语义）
│  ├─ translator.test.js    物模型映射
│  └─ roundtrip.test.js     模拟源最小闭环：上报→决策→命令→回读
└─ README.md              操作说明（如何启动/验证/换真实源）
```

### 4.1 配置与凭据边界

- 运行配置：`.local/gateway.json`（端口、设备 id、模拟/真实源开关）——**不提交**。
- 真实 IoTDA 凭据（device_id/secret、endpoint）：`.local/gateway-iotda.json`——**不提交、不进日志**。
- 无凭据时默认启动模拟源，保证任何环境可复现闭环。

---

## 5. 验证计划（本阶段）

1. **契约层单测**：Contract 往返、非法枚举/未知字段拒绝（对齐 agent 自检断言）。
2. **模拟最小闭环**：启动 Gateway（模拟源）→ 轮询 `/snapshot` → POST `set_light` → 回读 → 断言；
   再验证 `MODE_CONFLICT`、`UNKNOWN(超时)` 语义。
3. **页面对接（可选）**：Harmony 演示模式关闭后指向 `http://127.0.0.1:<port>`，人工确认页面渲染。
4. **证据记录**：测试输出写入 `gateway/tests/evidence/`（可提交的纯文本证据，无凭据）。

真实 IoTDA 接入（`iotda_source.js`）与 Agent `RealGatewayAdapter` 为后续任务，本文件不冻结其内部实现。
