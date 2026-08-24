# Device Contract v0.1-rc1

> 状态：**Release Candidate 1（RC1）**
> 适用范围：当前最小智能照明系统——WS63 + PIR 人体红外传感器 + 光敏传感器 + RGB 灯。
> 本文定义的是**设备语义契约（Device Contract）**，不绑定 MQTT Topic、IoTDA API、串口格式、NearLink 或其他传输方式。
> Agent 只能依赖本文定义的 Tool / 数据模型；底层传输由 Gateway / Adapter 负责适配。

---

## 1. 设计目标

本契约用于保证硬件侧和 Agent 侧可以独立开发，并在后续接入真实 Gateway、IoTDA、NearLink 或串口时不修改 Agent 上层逻辑。

当前系统只声明已经具备或正在验证的能力：

- PIR：仅表示**当前是否检测到人体红外触发**，字段名为 `motion_detected`；
- 光敏：仅表示环境**明 / 暗二值状态**，字段名为 `is_bright`；
- RGB 灯：当前仅抽象为灯的 `ON / OFF`；
- 控制模式：`AUTO / REMOTE`；
- 设备状态、事件、命令和命令结果均可被 Gateway / Agent 统一处理。

### 1.1 明确不做的事情

当前 RC1 不定义：

- 房间持续占用状态 `occupancy`；
- 光照 lux 数值；
- RGB 颜色控制；
- PWM 亮度控制；
- 本 RC 未覆盖的其他传感、执行与显示能力；
- MQTT Topic、IoTDA Topic、串口帧或 NearLink UUID；
- 通过软件状态冒充物理验证。

---

## 2. 术语和责任边界

### 2.1 Device

真实 WS63 节点及其直接连接的传感器 / 执行器。

Device 负责：

- 采集 PIR 和光敏状态；
- 执行本地 AUTO 规则；
- 执行 REMOTE 模式下的灯控制命令；
- 输出 DeviceState、DeviceEvent、CommandResult；
- 保证 `boot_id`、`seq`、`uptime_ms` 语义正确。

### 2.2 Gateway / Adapter

负责把真实传输协议转换为本契约的数据模型。

Gateway 负责：

- 维护设备最近一次状态时间；
- 计算状态新鲜度与可用性；
- 关联 `request_id` 与 `command_result`；
- 提供超时、重试和幂等支持；
- 向 Agent 暴露统一 Tool 接口；
- 隐藏 MQTT / IoTDA / 串口 / NearLink 细节。

### 2.3 Agent

Agent 不直接依赖任何物理引脚、MQTT Topic、IoTDA API 或串口格式，只使用本文定义的 Tool。

---

## 3. 公共设备消息头

所有 **Device → Gateway** 的消息都必须包含以下公共字段：

```json
{
  "schema_version": "0.1-rc1",
  "type": "state | event | command_result",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 128,
  "uptime_ms": 382901
}
```

字段说明：

| 字段 | 类型 | 约束 | 含义 |
|---|---|---|---|
| `schema_version` | string | 必须为 `0.1-rc1` | 契约版本 |
| `type` | string | `state/event/command_result` | 消息类型 |
| `device_id` | string | 非空、稳定 | 真实设备逻辑 ID |
| `boot_id` | string | 每次设备启动必须变化 | 区分不同启动周期 |
| `seq` | integer | 同一 `boot_id` 内严格单调递增 | 消息顺序 |
| `uptime_ms` | integer | `>= 0` | 本次启动后的运行时间 |

### 3.1 `boot_id` 规则

- 每次设备重启后 `boot_id` 必须变化；
- `seq` 只要求在同一个 `boot_id` 内严格递增；
- 设备重启后允许 `seq` 从 0 或 1 重新开始；
- Gateway 判断消息新旧时必须同时比较 `boot_id + seq`，不能只比较 `seq`；
- `boot_id` 的实现可以是随机值、启动计数器或其他可区分本次启动的标识。

### 3.2 `seq` 规则

`seq` 对所有 Device 出站消息统一排序，包括：

- `state`；
- `event`；
- `command_result`。

不要求连续，但不能在同一 `boot_id` 内回退或重复。

---

## 4. DeviceState

### 4.1 数据结构

```json
{
  "schema_version": "0.1-rc1",
  "type": "state",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 128,
  "uptime_ms": 382901,
  "sensors": {
    "motion_detected": true,
    "is_bright": false,
    "temperature_centi": 2534,
    "humidity_centi": 4520,
    "th_sensor_ok": true
  },
  "actuators": {
    "light": {
      "reported": {
        "power": "ON"
      }
    }
  },
  "control_mode": "AUTO"
}
```

### 4.2 字段定义

#### `sensors.motion_detected`

类型：`boolean`

语义：PIR 当前是否检测到人体红外触发。

```text
true  = PIR 当前处于触发状态
false = PIR 当前未触发
```

**禁止解释为“房间持续有人”。**

如果 Agent 需要 `occupancy`，应在软件侧根据 `motion_changed` 事件、时间窗口、历史状态或其他传感器进行推断。

#### `sensors.is_bright`

类型：`boolean`

语义：当前光敏输入判断环境是否明亮。

```text
true  = 明亮
false = 黑暗 / 不够亮
```

当前硬件没有可靠 lux 数值，因此不得对外伪造 lux。

#### `sensors.temperature_centi`

类型：`integer`

语义：AHT20 温湿度传感器采集的环境温度，单位为摄氏度 × 100（centi-degrees）。例如 `2534` 表示 25.34 °C，`-500` 表示 -5.00 °C。

仅当 `th_sensor_ok == true` 时该值视为有效；否则为上次成功读数或 0，不得作为当前事实。

#### `sensors.humidity_centi`

类型：`integer`

语义：AHT20 采集的相对湿度，单位为 %RH × 100。例如 `4520` 表示 45.20 %RH。范围 0..10000。

仅当 `th_sensor_ok == true` 时该值视为有效。

#### `sensors.th_sensor_ok`

类型：`boolean`

语义：AHT20 温湿度传感器最近一次采样是否成功（I2C 通信、状态位和 CRC 校验均通过）。`false` 表示传感器不可用或读数异常，此时温湿度值为陈旧数据，不得作为当前环境事实。

#### `actuators.light.reported.power`

类型：`"ON" | "OFF"`

语义：设备固件维护并报告的灯输出状态。

**重要：`reported.power` 只代表软件 / GPIO 控制层认为输出已经处于该状态，不代表已经通过独立传感器或人工观察确认实体灯真的亮灭。**

比赛 E4 的实体行为验证必须单独记录，不能用 `reported.power` 代替。

#### `control_mode`

类型：`"AUTO" | "REMOTE"`

含义见第 8 节。

---

## 5. 设备在线与状态新鲜度

DeviceState 中**不得**包含 `online` 字段。

原因：设备真正离线后无法主动发送 `online=false`。

在线 / 陈旧状态由 Gateway 根据最后一次收到 DeviceState 的时间计算。

建议 Gateway 暴露：

```json
{
  "availability": "ONLINE",
  "last_state_age_ms": 1200,
  "received_at": "2026-08-21T13:50:01+08:00"
}
```

推荐规则：

```text
last_state_age_ms <= 15000  → ONLINE
last_state_age_ms > 15000   → STALE
明确检测到连接断开         → OFFLINE
```

Agent 对 `STALE` 或 `OFFLINE` 的设备：

- 不得把旧状态当作当前事实；
- 不得基于陈旧传感器数据做自治决策；
- 控制 Tool 应返回不可确认 / 不可执行状态，而不是假设设备仍在线。

---

## 6. State 上报策略

Device 应：

1. 状态变化时立即发送一次 `state`；
2. 即使状态没有变化，也建议每 **5 秒**发送一次 `state`；
3. 每次发送都更新 `seq` 和 `uptime_ms`。

这份周期状态同时承担心跳作用，RC1 不单独定义 heartbeat 消息。

---

## 7. DeviceEvent

事件用于描述“刚刚发生了什么”，供 Agent 主动唤醒和重规划。

### 7.1 PIR 变化

```json
{
  "schema_version": "0.1-rc1",
  "type": "event",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 129,
  "uptime_ms": 383210,
  "name": "motion_changed",
  "data": {
    "from": false,
    "to": true
  }
}
```

### 7.2 明暗变化

```json
{
  "schema_version": "0.1-rc1",
  "type": "event",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 130,
  "uptime_ms": 384000,
  "name": "brightness_changed",
  "data": {
    "from": true,
    "to": false
  }
}
```

### 7.3 灯 reported 状态变化

```json
{
  "schema_version": "0.1-rc1",
  "type": "event",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 131,
  "uptime_ms": 384250,
  "name": "light_reported_changed",
  "caused_by": {
    "request_id": "cmd-20260821-001"
  },
  "data": {
    "from": "OFF",
    "to": "ON"
  }
}
```

若状态变化由本地 AUTO 规则触发，`caused_by` 可以省略或标记：

```json
{
  "source": "LOCAL_AUTO"
}
```

### 7.4 控制模式变化

```json
{
  "schema_version": "0.1-rc1",
  "type": "event",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 132,
  "uptime_ms": 384300,
  "name": "control_mode_changed",
  "caused_by": {
    "request_id": "cmd-20260821-002"
  },
  "data": {
    "from": "AUTO",
    "to": "REMOTE"
  }
}
```

### 7.5 RC1 事件名

当前只定义：

```text
motion_changed
brightness_changed
light_reported_changed
control_mode_changed
```

---

## 8. 控制模式语义

### 8.1 AUTO

在 `AUTO` 模式下，由 WS63 本地规则控制灯：

```text
motion_detected == true
AND is_bright == false
→ light.reported.power = ON

其他情况
→ light.reported.power = OFF
```

#### AUTO 模式收到 `set_light`

必须返回：

```text
FAILED / MODE_CONFLICT
```

不得临时执行后再被本地规则覆盖。

### 8.2 REMOTE

在 `REMOTE` 模式下：

- PIR 和光敏继续采集、上报和产生事件；
- 本地 AUTO 规则不得自动改变灯；
- `set_light` 可以执行。

### 8.3 模式切换语义

#### `AUTO → REMOTE`

切换完成后保留当时的 `reported.power`，直到收到新的 `set_light` 命令。

#### `REMOTE → AUTO`

切换完成后立即根据当前 `motion_detected` 与 `is_bright` 重新计算本地 AUTO 规则，并更新 `reported.power`。

---

## 9. Command

### 9.1 公共结构

```json
{
  "schema_version": "0.1-rc1",
  "type": "command",
  "request_id": "cmd-20260821-001",
  "device_id": "room_node_01",
  "command": "set_light",
  "args": {}
}
```

字段说明：

| 字段 | 规则 |
|---|---|
| `request_id` | 系统范围内唯一，由 Agent / Gateway 生成 |
| `device_id` | 目标真实设备 |
| `command` | 命令名 |
| `args` | 命令参数 |

### 9.2 `request_id`

- 必须是系统范围内唯一的不透明字符串；
- 建议使用 UUIDv4 / ULID 或等效方式生成；
- Device / Gateway 必须基于它实现幂等和结果关联；
- Agent 不应根据 `request_id` 内容推断业务语义。

---

## 10. `set_light`

### 10.1 请求

```json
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

`power` 只允许：

```text
ON
OFF
```

### 10.2 执行前提

只有当：

```text
control_mode == REMOTE
```

时允许执行。

AUTO 模式必须返回：

```text
FAILED / MODE_CONFLICT
```

---

## 11. `set_control_mode`

### 11.1 请求

```json
{
  "schema_version": "0.1-rc1",
  "type": "command",
  "request_id": "cmd-20260821-002",
  "device_id": "room_node_01",
  "command": "set_control_mode",
  "args": {
    "mode": "REMOTE"
  }
}
```

`mode` 只允许：

```text
AUTO
REMOTE
```

---

## 12. CommandResult

### 12.1 成功

```json
{
  "schema_version": "0.1-rc1",
  "type": "command_result",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 133,
  "uptime_ms": 384600,
  "request_id": "cmd-20260821-001",
  "command": "set_light",
  "status": "SUCCESS",
  "reported": {
    "light": {
      "power": "ON"
    }
  }
}
```

`SUCCESS` 的严格语义是：

> 命令通过参数与模式检查，GPIO / 软件输出状态已设置，固件维护的 `reported.power` 已更新。

它**不等于**：

- 独立光学传感器确认；
- 摄像头确认；
- 人工肉眼确认；
- 比赛 E4 实体闭环确认。

### 12.2 失败

```json
{
  "schema_version": "0.1-rc1",
  "type": "command_result",
  "device_id": "room_node_01",
  "boot_id": "boot-a1b2c3",
  "seq": 134,
  "uptime_ms": 384700,
  "request_id": "cmd-20260821-003",
  "command": "set_light",
  "status": "FAILED",
  "error": {
    "code": "MODE_CONFLICT",
    "message": "set_light is not allowed while control_mode=AUTO"
  }
}
```

---

## 13. 错误码

RC1 至少支持以下错误码：

| code | 含义 |
|---|---|
| `INVALID_ARGUMENT` | 参数缺失、类型错误或超出允许值 |
| `UNKNOWN_DEVICE` | 目标设备不存在或无法路由 |
| `MODE_CONFLICT` | 当前控制模式不允许该命令 |
| `ACTUATOR_ERROR` | 执行器控制调用发生明确错误 |
| `UNSUPPORTED_COMMAND` | 当前设备不支持该命令 |
| `REQUEST_ID_CONFLICT` | 同一 `request_id` 被用于不同命令内容 |

### 13.1 超时不是 FAILED

如果 Agent / Gateway 在规定时间内没有收到 `command_result`：

```text
Tool 结果 = UNKNOWN
```

不得直接推断：

```text
SUCCESS
或
FAILED
```

因为命令可能：

- 已执行但结果丢失；
- 正在执行；
- 根本没有到达设备。

---

## 14. 幂等、超时与重试

### 14.1 幂等

`request_id` 是幂等键。

#### 相同 `request_id` + 相同命令内容

Device / Gateway：

- 不得重复执行；
- 应返回第一次执行产生的原始 `command_result`。

#### 相同 `request_id` + 不同命令内容

必须拒绝：

```text
FAILED / REQUEST_ID_CONFLICT
```

### 14.2 Agent 等待超时

推荐：

```text
COMMAND_RESULT_TIMEOUT = 5s
```

5 秒内未收到结果：

```text
status = UNKNOWN
```

### 14.3 重试

重试时必须复用**原 `request_id`**，不能生成新的 request_id 再执行同一动作，否则会破坏幂等。

推荐 RC1：

```text
首次发送
→ 最多等待 5s
→ 超时后允许重发 1 次（同 request_id）
→ 仍无结果则返回 UNKNOWN
```

Agent 遇到 `UNKNOWN` 后，应通过 `get_state` 或后续状态事件重新确认实际状态，而不是再次盲目执行。

---

## 15. Agent Tool 接口

Agent 层只依赖以下 Tool。

### 15.1 `get_state`

```text
get_state(device_id) -> DeviceSnapshot
```

建议返回：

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
      "is_bright": false,
      "temperature_centi": 2534,
      "humidity_centi": 4520,
      "th_sensor_ok": true
    },
    "actuators": {
      "light": {
        "reported": {
          "power": "ON"
        }
      }
    },
    "control_mode": "AUTO"
  },
  "gateway": {
    "availability": "ONLINE",
    "last_state_age_ms": 1200
  }
}
```

若状态陈旧：

```json
{
  "gateway": {
    "availability": "STALE",
    "last_state_age_ms": 18420
  }
}
```

Agent 不得把 STALE 状态作为当前环境事实使用。

### 15.2 `set_light`

```text
set_light(device_id, power, request_id?) -> ToolExecutionResult
```

Tool 内部负责：

- 生成 / 维护 `request_id`；
- 发送 command；
- 等待 command_result；
- 5 秒超时；
- 幂等重试；
- 返回 `SUCCESS / FAILED / UNKNOWN`。

### 15.3 `set_control_mode`

```text
set_control_mode(device_id, mode, request_id?) -> ToolExecutionResult
```

### 15.4 `subscribe_events`

```text
subscribe_events(device_id, callback)
```

向 Agent runtime 推送规范化的 `DeviceEvent`。

Agent 不应知道这些事件底层来自 MQTT、IoTDA、串口还是 NearLink。

---

## 16. ToolExecutionResult

Tool 层统一返回：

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

失败：

```json
{
  "request_id": "cmd-20260821-001",
  "status": "FAILED",
  "error": {
    "code": "MODE_CONFLICT",
    "message": "set_light is not allowed while control_mode=AUTO"
  }
}
```

超时未知：

```json
{
  "request_id": "cmd-20260821-001",
  "status": "UNKNOWN",
  "error": {
    "code": "RESULT_TIMEOUT",
    "message": "No command_result received within 5 seconds"
  }
}
```

`RESULT_TIMEOUT` 是 Tool 层状态，不要求 Device 生成该错误码。

---

## 17. Mock Device Adapter 要求

刘川可以立即基于本契约实现 Mock Adapter。

Mock 必须模拟：

- `DeviceState`；
- `DeviceEvent`；
- `CommandResult`；
- `AUTO / REMOTE`；
- `request_id` 幂等；
- 5 秒超时 / UNKNOWN；
- `boot_id` 重启语义；
- 状态陈旧；
- 事件订阅。

### 17.1 Mock AUTO 规则

```text
motion_detected && !is_bright
→ reported.power = ON

否则
→ reported.power = OFF
```

### 17.2 Mock 模式冲突

```text
AUTO + set_light
→ FAILED / MODE_CONFLICT
```

### 17.3 Mock REMOTE 控制

```text
set_control_mode(REMOTE)
→ SUCCESS

set_light(ON)
→ SUCCESS
→ light_reported_changed
→ state.reported.power = ON
```

---

## 18. Agent 最小测试场景

### 场景 A：明确控制

用户：

```text
把灯打开。
```

预期：

```text
get_state
→ 若 AUTO：set_control_mode(REMOTE)
→ set_light(ON)
→ 等待 command_result
→ get_state / event 确认 reported.power=ON
```

注意：这里只能确认软件 reported 状态，不能宣称已经完成 E4 实体验证。

### 场景 B：模糊需求

用户：

```text
屋里有点暗。
```

预期：

```text
get_state
→ 必须确认状态 FRESH / ONLINE
→ 读取 is_bright
→ 根据 Agent 策略决定是否切 REMOTE 并开灯
→ 执行后检查结果
```

若状态 STALE：

```text
不得使用旧 is_bright 做自动控制
```

### 场景 C：事件驱动

```text
motion_changed: false → true
```

预期：

```text
Agent 被事件唤醒
→ get_state
→ 判断状态新鲜度
→ 读取 motion_detected + is_bright
→ 根据授权 / 策略规划动作
→ 必要时切 REMOTE
→ set_light
→ 验证 reported 结果
```

---

## 19. 硬件侧最小实现要求

硬件侧 RC1 至少需要做到：

- [ ] `motion_detected` 由 PIR 去抖后的真实数字输入产生；
- [ ] `is_bright` 由光敏真实数字输入产生；
- [ ] `light.reported.power` 来自固件维护的输出状态；
- [ ] 每次启动生成新的 `boot_id`；
- [ ] 同一启动周期内 `seq` 严格递增；
- [ ] 状态变化时立即上报 state；
- [ ] 每 5 秒周期上报 state；
- [ ] 产生 `motion_changed`；
- [ ] 产生 `brightness_changed`；
- [ ] 产生 `light_reported_changed`；
- [ ] 实现 `AUTO / REMOTE`；
- [ ] AUTO 下拒绝 `set_light`；
- [ ] REMOTE 下执行 `set_light`；
- [ ] 实现 `set_control_mode`；
- [ ] 根据 `request_id` 去重；
- [ ] 返回规范 `command_result`。

---

## 20. 软件侧最小实现要求

Agent / Gateway 侧 RC1 可以立即开发：

- [ ] `DeviceState` 数据模型；
- [ ] `DeviceEvent` 数据模型；
- [ ] `CommandResult` 数据模型；
- [ ] `ToolExecutionResult` 数据模型；
- [ ] `get_state` Tool；
- [ ] `set_light` Tool；
- [ ] `set_control_mode` Tool；
- [ ] `subscribe_events`；
- [ ] `request_id` 生成、关联和幂等；
- [ ] 状态新鲜度计算；
- [ ] STALE / OFFLINE 拒绝策略；
- [ ] 5 秒 CommandResult 超时；
- [ ] UNKNOWN 语义；
- [ ] Mock Device Adapter；
- [ ] 三种 Agent 最小场景测试。

---

## 21. 传输适配边界

以下内容不属于 Device Contract，本文件不冻结：

```text
MQTT Topic
IoTDA 物模型路径
串口帧格式
NearLink UUID
HTTP Endpoint
MQTT QoS
TLS 参数
```

未来真实接入时应实现类似：

```text
Agent
  ↓
Tool Layer
  ↓
Device Adapter Interface
  ├── MockDeviceAdapter
  └── RealGatewayAdapter
          ├── IoTDA / MQTT
          ├── Serial
          └── NearLink Gateway
```

替换 Adapter 时，Agent Planner、Memory 和 Tool 调用语义不应改变。

---

## 22. 物理验证边界

本契约中的：

```text
reported.power = ON
CommandResult.status = SUCCESS
```

最多证明设备软件认为 GPIO 输出已设置成功。

它们不能单独作为比赛 E4 / E5 的实体证据。

真实 E4 应另外记录：

```text
具体板卡
固件哈希
真实输入刺激
串口 / Gateway 日志
实际灯具行为
独立影像或人工验证
测试时间
测试结论
```

Device Contract 负责机器语义一致性，实体证据链由 HIL / 比赛验证流程负责。

---

## 23. RC1 → v0.1 frozen 的进入条件

本文当前版本为：

```text
Device Contract v0.1-rc1
```

满足以下条件后再升级为 `v0.1 frozen`：

- [x] DeviceState JSON Schema 完成；
- [x] DeviceEvent JSON Schema 完成；
- [x] Command JSON Schema 完成；
- [x] CommandResult JSON Schema 完成；
- [ ] AUTO / REMOTE 冲突语义在 Mock 测试中验证；
- [ ] request_id 幂等测试通过；
- [ ] 5 秒超时与 UNKNOWN 测试通过；
- [ ] boot_id + seq 重启场景测试通过；
- [ ] 状态 STALE 测试通过；
- [ ] 硬件和 Agent 双方 review 通过。

在此之前，双方可以按 RC1 并行开发模型、Tool、Planner 和 Mock，但不得将本文称为最终冻结接口。

---

## 24. 给 Agent 开发侧的执行说明

> 这是 `Device Contract v0.1-rc1`。可以据此开发 Agent 的设备模型、Tool、Planner 和 Mock；字段与行为按本文实现，但传输适配暂时使用 Mock。Agent 不直接依赖 MQTT Topic、IoTDA API 或串口格式。待 JSON Schema、AUTO 冲突语义、超时、幂等及错误码验证完成并合入仓库后，再升级为 `v0.1 frozen`。
