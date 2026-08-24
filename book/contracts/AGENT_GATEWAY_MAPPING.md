# Agent—Gateway 接口映射（Device Contract v0.1-rc1）

> 状态：**FROZEN MAPPING**
>
> 唯一语义依据：[`DEVICE_CONTRACT.md`](DEVICE_CONTRACT.md) 与
> [`device-contract.schema.json`](device-contract.schema.json)。
>
> Python `gateway/iot_gateway/` 是正式 Gateway；Node.js `gateway.js + internal/*.js`
> 仅为离线模拟参考，不是 Agent 的正式传输接口。
>
> Harmony 正式页面**不直接连接**正式 Gateway，也不使用第 10 节的诊断 relay；
> 它只连接 [`agent/src/service/http_server.cj`](../../agent/src/service/http_server.cj)
> 提供的 Product Agent requests / authorizations / tasks / snapshot 四接口。

## 0. 产品运行时边界

本文件定义的是 `Agent ↔ Gateway` 的设备 Tool 传输接口，不是 OpenHarmony 的应用接口。
正式产品主链路固定为：

```text
OpenHarmony 应用 ↔ Product Agent ↔ RealGatewayAdapter ↔ Gateway ↔ IoTDA / 设备
```

OpenHarmony 正式应用不得直接调用本文件的状态、事件或命令端点，也不得持有
`GATEWAY_API_TOKEN`、IoTDA 凭据或设备 Secret。人工只读诊断可以直接访问 Gateway，
但不属于产品主链路，也不能作为 E5 证据。`OpenHarmony ↔ Agent` 的请求、授权、任务
状态和事件服务由 [`openharmony-agent-service-contract.md`](openharmony-agent-service-contract.md)
单独定义；该契约当前仍为 DRAFT。

## 1. 三层名称与一一对应关系

| Device Contract Tool（snake_case） | 仓颉 `RealGatewayAdapter`（camelCase） | 正式 Gateway 传输接口 |
|---|---|---|
| `get_state(device_id) -> DeviceSnapshot` | `getState(deviceId)` | `GET /v1/devices/{device_id}/state` |
| `set_light(device_id, power, request_id?) -> ToolExecutionResult` | `setLight(deviceId, power, requestId)` | `POST /v1/commands`，`command=set_light` |
| `set_control_mode(device_id, mode, request_id?) -> ToolExecutionResult` | `setControlMode(deviceId, mode, requestId)` | `POST /v1/commands`，`command=set_control_mode` |
| `subscribe_events(device_id, callback)` | `subscribeEvents(deviceId, callback)` | `GET /v1/devices/{device_id}/events`，SSE |
| `unsubscribe_events(device_id)` | `unsubscribeEvents(deviceId)` | Agent 主动关闭 SSE；Gateway 自动清理订阅 |

可直接转发给实现者的精确映射：

```text
get_state(device_id) -> DeviceSnapshot
  = RealGatewayAdapter.getState(deviceId)
  = GET /v1/devices/{device_id}/state

set_light(device_id, power, request_id?) -> ToolExecutionResult
  = RealGatewayAdapter.setLight(deviceId, power, requestId)
  = POST /v1/commands，command=set_light

set_control_mode(device_id, mode, request_id?) -> ToolExecutionResult
  = RealGatewayAdapter.setControlMode(deviceId, mode, requestId)
  = POST /v1/commands，command=set_control_mode

subscribe_events(device_id, callback)
  = RealGatewayAdapter.subscribeEvents(deviceId, callback)
  = GET /v1/devices/{device_id}/events（SSE）

unsubscribe_events(device_id)
  = RealGatewayAdapter.unsubscribeEvents(deviceId)
  = Agent 主动关闭 SSE 连接；Gateway 自动清理订阅
```

刘川编写 Agent 时只调用仓颉函数，**不要**在 Planner、Tool 或业务代码中拼接 URL、
MQTT Topic、Authorization Header 或 JSON。上述传输细节全部封装在
`RealGatewayAdapter` 内。

特别说明：

- `--real-command` 在进入 Planner 前必须先调用 `GET /health`；只有
  `ok=true` 且 `gateway.control_owner="agent"` 时才允许发送任何命令 POST；
  字段缺失、非法值、`presence_policy`、非 200 或传输异常都必须拒绝且不发送 POST；
- 客户端预检不构成最终授权。正式 Gateway 必须在每个 `POST /v1/commands`
  的变更边界重新读取运行时 `control_owner`；非 `agent` 时在读取请求体、进入
  command admission 或调用 executor 前返回 HTTP 409，并以 `Connection: close`
  结束该连接；
- 该准入门只限制命令路径，`getState()` 与 `subscribeEvents()` 的只读使用不受影响；
- `getState()` 是 Agent 侧包装名，Gateway 的现有正式 URL
  `/v1/devices/{device_id}/state` **不会改名**；
- Tool 层的 `request_id?` 只是调用语义上的可选参数；进入 Adapter 前必须生成具体、
  非空、系统范围唯一的 `String`；
- 同一动作重试必须复用原 `requestId`，不能生成新值破坏幂等；
- `subscribeEvents` 回调只接收完整 `DeviceEvent`，不接收 `DeviceState` 心跳；
- 事件只负责唤醒 Agent。收到事件后调用 `getState()`，以最新
  `DeviceSnapshot` 作为当前事实；
- 人工诊断查看状态可直接打开；该路径不是 OpenHarmony 正式接口：
  <http://127.0.0.1:8787/v1/devices/room_node_01/state>。

## 2. 刘川可直接复制的最终仓颉接口声明

```cangjie
package agent.adapter

import agent.contract.*

/// Agent 上层只依赖此接口，不感知 HTTP、SSE、IoTDA 或 MQTT。
public interface DeviceAdapter {
    /// GET /v1/devices/{deviceId}/state
    func getState(deviceId: String): DeviceSnapshot

    /// POST /v1/commands，command=set_light。
    /// requestId 在调用本方法前必须已经具体化，且作为幂等键复用。
    func setLight(
        deviceId: String,
        power: Power,
        requestId: String
    ): ToolExecutionResult

    /// POST /v1/commands，command=set_control_mode。
    func setControlMode(
        deviceId: String,
        mode: ControlMode,
        requestId: String
    ): ToolExecutionResult

    /// GET /v1/devices/{deviceId}/events，Accept: text/event-stream。
    /// 回调只接收冻结契约定义的 DeviceEvent。
    func subscribeEvents(
        deviceId: String,
        callback: (DeviceEvent) -> Unit
    ): Unit

    /// 主动关闭该设备对应的 SSE 连接；重复调用应安全。
    func unsubscribeEvents(deviceId: String): Unit
}
```

仓库历史 Mock 接口若仍出现 `AdapterMessage(State | Event)`，真实
`RealGatewayAdapter` 应以本文件和冻结契约为准：SSE 订阅只暴露 `DeviceEvent`，
状态统一由 `getState()` 获取。

## 3. `getState` 调用示例

```cangjie
let deviceId = "room_node_01"
let snapshot = adapter.getState(deviceId)

match (snapshot.gateway.availability) {
    case Availability.ONLINE =>
        // 只有 ONLINE 快照可作为当前传感器事实继续规划。
        let motion = snapshot.device.sensors.motion_detected
        let bright = snapshot.device.sensors.is_bright
        println("motion=${motion}, bright=${bright}")
    case Availability.STALE =>
        // 不使用旧传感器值做自治决策，也不立即下发控制命令。
        println("device state is stale")
    case Availability.OFFLINE =>
        println("device is offline")
}
```

## 4. `subscribeEvents` 调用示例

```cangjie
let deviceId = "room_node_01"

adapter.subscribeEvents(deviceId, { event: DeviceEvent =>
    // DeviceEvent 只表示“刚刚发生了什么”，不保证回调执行时仍是当前状态。
    // 实际工程中建议这里只投递到 Agent runtime 队列，避免阻塞 SSE 读取线程。
    runtimeQueue.offer(event)
})

// Agent runtime 被事件唤醒后重新取事实，而不是直接把 event.data 当当前状态。
let event = runtimeQueue.take()
let snapshot = adapter.getState(deviceId)
if (snapshot.gateway.availability == Availability.ONLINE) {
    planner.replan(event, snapshot)
}

// 页面退出、Agent 停止或切换设备时：
adapter.unsubscribeEvents(deviceId)
```

实现约束：

- 同一 `deviceId` 重复调用 `subscribeEvents` 时，先关闭旧连接再建立新连接；
- `unsubscribeEvents` 主动关闭 HTTP/SSE 响应流，并允许重复调用；
- Gateway 在 socket 断开后自动执行退订和队列清理；
- SSE 不承诺事件永久保存或断线补发，Agent 不应依赖 `Last-Event-ID` 恢复事实。

## 5. HTTP 请求示例

### 5.0 命令控制权准入

```http
GET /health HTTP/1.1
Host: 127.0.0.1:8787
Authorization: Bearer <token>
```

命令路径只接受以下必要字段成立的响应；Gateway 可以同时返回其他运行状态：

```json
{
  "ok": true,
  "gateway": {
    "control_owner": "agent"
  }
}
```

此检查必须发生在 Planner/Tool 可能发送第一条命令之前。它不是设备状态读取，不能用
`DeviceSnapshot.gateway.availability` 代替。Gateway 随后仍会对每条命令 POST 执行同一
控制权判定，以消除预检与执行之间的竞态和旁路客户端风险。

### 5.1 获取状态

```http
GET /v1/devices/room_node_01/state HTTP/1.1
Host: 127.0.0.1:8787
Authorization: Bearer <token>
```

```json
{
  "device": {
    "schema_version": "0.1-rc1",
    "type": "state",
    "device_id": "room_node_01",
    "boot_id": "boot-a1b2c3",
    "seq": 128,
    "uptime_ms": 382901,
    "sensors": {
      "motion_detected": true,
      "is_bright": false
    },
    "actuators": {
      "light": {
        "reported": {
          "power": "ON"
        }
      }
    },
    "control_mode": "REMOTE"
  },
  "gateway": {
    "availability": "ONLINE",
    "last_state_age_ms": 1200,
    "received_at": "2026-08-21T13:50:01.000Z"
  }
}
```

### 5.2 设置灯

```http
POST /v1/commands HTTP/1.1
Host: 127.0.0.1:8787
Content-Type: application/json
Authorization: Bearer <token>

{
  "schema_version": "0.1-rc1",
  "type": "command",
  "request_id": "cmd-20260821-001",
  "device_id": "room_node_01",
  "command": "set_light",
  "args": {
    "power": "ON"
  }
}
```

```json
{
  "request_id": "cmd-20260821-001",
  "status": "SUCCESS",
  "result": {
    "reported": {
      "light": {
        "power": "ON"
      }
    }
  }
}
```

### 5.3 切换控制模式

`setControlMode(deviceId, ControlMode.REMOTE, requestId)` 使用同一
`POST /v1/commands`，请求体中的差异只有：

```json
{
  "command": "set_control_mode",
  "args": {
    "mode": "REMOTE"
  }
}
```

完整请求仍必须包含 `schema_version`、`type`、`request_id` 和 `device_id`。

## 6. SSE 请求与响应示例

```http
GET /v1/devices/room_node_01/events HTTP/1.1
Host: 127.0.0.1:8787
Accept: text/event-stream
Authorization: Bearer <token>
Cache-Control: no-cache
```

```text
id: boot-a1b2c3:129
event: motion_changed
data: {"schema_version":"0.1-rc1","type":"event","device_id":"room_node_01","boot_id":"boot-a1b2c3","seq":129,"uptime_ms":383210,"name":"motion_changed","data":{"from":false,"to":true}}

: heartbeat

```

规则：

- `data` 是经过冻结 JSON Schema 校验的**完整 `DeviceEvent`**；
- `event` 只允许 `motion_changed`、`brightness_changed`、
  `light_reported_changed`、`control_mode_changed`；
- `id` 为 `{boot_id}:{seq}`，只用于当前事件标识，不代表 Gateway 永久保存事件；
- `: heartbeat` 是 SSE 传输层注释，不是 `DeviceEvent`，不得送入 Planner；
- 未设置 `GATEWAY_API_TOKEN` 时可省略 Authorization；设置后所有接口都必须携带
  `Bearer` token。

## 7. request_id 具体化规则

Tool 层可以接受 `request_id?`，但 Adapter 接口只接受具体 `String`：

```text
Tool.set_light(device_id, power, request_id?)
    -> 若 request_id 已存在：原值传给 adapter.setLight(...)
    -> 若 request_id 缺省：先生成 UUIDv4/ULID 等唯一值
    -> adapter.setLight(device_id, power, concrete_request_id)
```

禁止在 HTTP 失败后为同一动作生成新 ID 再试。需要重试时复用原 ID；收到明确
`FAILED` 后若用户重新规划并发起一个新的动作，才生成新的 ID。

## 8. 重连与异常处理规则

### 8.1 SSE 断线重连

1. 检测 EOF、超时或 socket 异常；
2. 关闭旧响应流并清除 Agent 本地订阅句柄；
3. 使用有上限的退避重新调用 `subscribeEvents`；
4. 连接恢复后立即调用 `getState(deviceId)`；
5. `getState` 校准失败时不交付该连接上的事件，继续有界退避重连；
6. 只有新快照为 `ONLINE` 时，才恢复依赖传感器事实的规划。

不要假定断线期间的事件会补发。事件丢失不影响恢复原则，因为当前事实来自
`getState()`，而不是事件历史。

### 8.2 STALE

- `getState()` 返回 `gateway.availability=STALE`；
- 不使用旧 `motion_detected/is_bright/reported.power` 作为当前事实；
- 不执行自治控制；正式 Gateway 会对控制请求返回
  `FAILED / STALE_STATE`；
- 等待新状态或重连后再次 `getState()`。

### 8.3 OFFLINE

- `getState()` 返回 `gateway.availability=OFFLINE`，或在从未收到状态时返回传输层
  `503 state unavailable`；
- 正式 Gateway 对控制请求返回 `FAILED / DEVICE_OFFLINE`；
- 不推断设备保持旧状态，不宣称控制成功。

### 8.4 UNKNOWN

- `UNKNOWN / RESULT_TIMEOUT` 表示结果无法确认，不等于 SUCCESS，也不等于 FAILED；
- POST 已尝试发送后的传输异常、HTTP 5xx、非法响应或响应 `request_id` 错配，
  均按 `UNKNOWN / RESULT_TIMEOUT` 保守映射；
- `POST /v1/commands` 返回 HTTP 409 且声明非 `agent` 控制权时，表示服务端已在
  executor 前明确拒绝；按路由失败处理，不得重解释为设备命令已执行；
- 保留原 `requestId`，不要盲目用新 ID 重复动作；
- 调用 `getState()` 检查 `reported` 当前事实，并等待后续真实事件/状态；
- 若仍无法确认，把不确定性显式返回给上层，不得编造执行结果。

## 9. Adapter 实现边界

`RealGatewayAdapter` 负责：

- base URL、URL 编码、Bearer Header、HTTP 状态码与 JSON 解析；
- 命令执行前通过 `/health` 强制确认 `gateway.control_owner=agent`；
- 依赖正式 Gateway 在命令 POST 边界再次执行控制权栅栏；
- 冻结模型的序列化/反序列化；
- request/response 与 `ToolExecutionResult` 的对应；
- SSE 读取、心跳过滤、断线重连和主动关闭；
- 将传输错误转换为 Agent 可处理的明确错误。

Planner、Memory、Tool 业务层不得知道：

- `/v1/...` URL；
- IoTDA/MQTT Topic；
- Huawei Cloud 设备 ID、服务 ID 或凭据；
- SSE 文本行格式。

## 10. 非默认诊断 relay（仅限 loopback）

`agent/src/api/agent_http_server.cj` 保留一条本机兼容诊断 relay。它不是 Harmony
正式产品接口，默认拒绝启动；显式启用后也只允许绑定 `127.0.0.1`，不能改为
`0.0.0.0`、局域网地址或其他主机名。relay 通过 `RealGatewayAdapter` 连接正式 Gateway
（默认 `127.0.0.1:8787`），供本机协议兼容和排障使用。

| 方法 | 路径 | 语义 |
|---|---|---|
| GET | `/health` | Agent API 状态 + 上游 Gateway 可达性（只读探测） |
| GET | `/api/v1/devices/{logical_device_id}/snapshot` | `DeviceSnapshot` JSON（转发 `getState`） |
| POST | `/api/v1/devices/{logical_device_id}/commands` | 请求体为完整 Device Contract `Command`，返回 `ToolExecutionResult` |
| GET | `/api/v1/devices/{logical_device_id}/events` | SSE：转发正式 Gateway 的 `DeviceEvent`（`Accept: text/event-stream`） |
| POST | `/api/v1/autonomy/confirm` | 正式自治链未建立时返回 `501`，不伪装成功 |

命令语义沿用正式 Gateway：`request_id` 幂等、ACK + 影子回读、`UNKNOWN`
保守映射均由 `RealGatewayAdapter` 封装。由于 relay 没有请求级 Token、主体绑定和
独立授权门，它不能替代 Product Agent，也不能作为正式产品链路或 E5 证据。启动方式：

```powershell
# 先确保正式 Gateway 以 agent 控制权运行，并提供 Gateway Bearer Token。
$env:JBG_AGENT_UNSAFE_RELAY_ENABLE = "true"
$env:GATEWAY_API_TOKEN = "<Agent-to-Gateway token>"
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --serve-relay [device_id]
# 可选端口：$env:JBG_AGENT_API_PORT = "8080"
# 地址固定为 127.0.0.1；JBG_AGENT_API_ADDR 的其他值会被拒绝。
```

兼容诊断客户端可使用 SSE（stdx 无 WebSocket server）；命令受理仍不等于实体执行
证据。若未来需要真机诊断，必须先增加独立请求认证、授权门和受控监听地址，再进行
新的安全审查；当前实现不得通过修改环境变量绕过 loopback 限制。
