# Conditional actuator evolution demo

本文件是可复用的演示蓝图，不是 EngineeringTask、Device Manifest 或 EngineeringResult，也不改变 `book/project.json.active_task`。

## Classification gate

只有目标设备已经存在于 `engineering/registry/devices/` 且活动 Manifest 与当前源码一致时，才能创建 `EVOLVE_DEVICE` 任务。草案、示例、Capability `TARGET/ABSENT` 行和 Engineering Memory 都不能建立设备存在性。

当前 `env_node_01` 仍为 `UNBOUND` CREATE_DEVICE 草案，因此风扇/继电器演示状态是：

```text
DEFERRED_PRECONDITION
```

不得创建第二个活动任务，不得把 `room_node_01` 仅因承担桥接转发就冒充执行器 capability provider。

## 可复用演示目标

当一个活动环境节点已经提供温湿度读取后，可按下面的能力差异演示设备演化：

```text
Before:
sensor.temperature.read                  CURRENT
sensor.humidity.read                     CURRENT
actuator.fan.power.read                  ABSENT / provider=null
actuator.fan.power.control               ABSENT / provider=null
automation.agent.thermal_comfort_to_fan  ABSENT / provider=null

After PLAN_ONLY:
原有温湿度能力保持 CURRENT
三个新增能力保持 TARGET / provider=null
```

只有真实实现和验证证据成立后，新增能力才能晋升 `CURRENT` 并填写 provider。

若用户手中只有未连接风扇的裸继电器，能力必须改为通用 `actuator.relay.switch.*`，不能宣称实体风扇控制。

## 未来 CodeArts PLAN_ONLY 输入

满足分类门后，再向 CodeArts 提交：

```text
请使用 inspect-aiot-project 与 evolve-device，只根据活动 Device Registry Manifest
判断分类。目标是在一个已经提供 temperature.read 与 humidity.read 的活动环境节点上
增加风扇或继电器控制演示。

execution_mode: PLAN_ONLY

本轮不得修改源码、Manifest、Registry、云端、串口或硬件，不得创建第二个 active_task。
先确认实体究竟是风扇还是裸继电器；型号、电气规格、驱动电路、GPIO、有效电平、
PWM/ON-OFF、反馈方式、断链安全状态、SLE 下行方式、云表示和舒适度策略都未知，
不得猜测。

输出 Classification、Before/After Capability Diff、Missing Information、版本化契约计划、
跨层影响、桥接归属、授权门和 Acceptance Matrix。若目标不是活动设备，返回
DEFERRED_PRECONDITION，不创建 EngineeringTask。
```

实际实例化时必须把“一个活动环境节点”替换为用户本轮明确指定、且 Registry 已验证存在的逻辑设备 ID。

## 契约和执行语义

- 只读环境契约不能原地静默加入首个执行器；必须建立新版本的环境执行契约和 Schema。
- bridge owner 只负责转发，状态、Command Result、事件和 capability provider 仍归属目标逻辑设备。
- 命令 ACK 不是成功；必须取得关联设备结果与一致的新鲜状态回读。
- 模糊请求如“屋里有点热”需要显式阈值、迟滞、目标状态、授权和失败策略。
- 策略缺失、状态 `STALE/OFFLINE`、SLE 断链或设备归属不确定时必须 `NEEDS_INPUT/NO_ACTION`。
- `UNKNOWN` 后只能以同一 `request_id` 查询和回读，不能盲目重发实体动作。

## 正式演示链

```text
用户“屋里有点热”
→ Harmony 提交自然语言请求
→ Product Agent 获取真实、新鲜温度
→ 策略与用户授权
→ Tool / RealGatewayAdapter
→ Gateway 按目标设备路由
→ IoTDA / bridge / 目标设备
→ 实体执行
→ 设备结果与状态回读
→ Gateway → Product Agent → Harmony
```

Harmony 仍不得构造 `set_fan`、选择 Gateway endpoint 或持有 Gateway/IoTDA 凭据。

## Acceptance Matrix

| 维度 | 最低验收 |
|---|---|
| STATE_ISOLATION | 环境快照新增执行器状态，灯光设备快照不变 |
| EVENT_ISOLATION | 执行器事件只归属目标环境设备 |
| COMMAND_ISOLATION | 执行器命令不触发灯光，灯光命令不进入环境设备 |
| FAILURE_ISOLATION | 执行器或桥接失败不破坏既有灯光链和 Gateway 主循环 |
| CLOUD_MAPPING_ISOLATION | R3 exact-model diff 列出同产品全部受影响设备 |
| BRIDGE_ATTRIBUTION | Command Result 的 device_id 是目标设备，bridge owner 只转发 |
| LINK_FAILURE_ISOLATION | 断链时目标设备 OFFLINE 且禁止动作，其他设备继续可用 |
| AGENT_FAIL_CLOSED | 否定、疑问、未知措辞、缺策略、STALE/OFFLINE 的命令调用数为 0 |
| PHYSICAL_READBACK | ACK 后必须有设备结果与新鲜 reported state；无实体反馈时不宣称风扇真实转动 |

所有 R3/R4 与 E2-E5 项在真正执行前均保持 `NOT_RUN/BLOCKED/UNKNOWN`。
