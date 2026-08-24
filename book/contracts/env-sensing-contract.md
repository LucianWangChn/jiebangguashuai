# Environment Sensing Device Contract v0.2-env-draft1

> 状态：**DRAFT**。当前只有契约与软件草案证据，尚未冻结为 RC。
> 适用范围：提供摄氏温度与相对湿度读数的环境传感节点，不绑定具体设备名、传感器型号、总线、引脚、无线角色或云产品。
> 本契约与 Device Contract v0.1-rc1 并存；不得修改或放宽现有灯光契约。

## 1. 设计目标

为异构环境传感节点提供稳定的应用语义。具体设备可以直连 Gateway，也可以经过 SLE、串口或其他桥接传输；传感器原始值换算、总线配置和无线帧属于驱动或 Transport Profile，不属于本契约。

本契约不定义：

- AHT20 或其他器件的寄存器、换算公式、地址和引脚；
- SLE UUID、Client/Server 角色、帧格式或 MTU；
- IoTDA Topic、产品 ID、服务 ID或云设备 ID；
- 任何尚未经过绑定、构建、烧录或实测的设备事实。

## 2. 公共消息头

所有状态和事件都包含：

```json
{
  "schema_version": "0.2-env-draft1",
  "type": "state | event",
  "device_id": "<logical_device_id>",
  "boot_id": "boot-...",
  "seq": 128,
  "uptime_ms": 382901
}
```

- `device_id` 是 Device Manifest 中的逻辑设备 ID。
- `boot_id` 每次启动变化。
- `seq` 在同一 `boot_id` 内严格单调递增。
- 消费者必须按 `device_id + boot_id + seq` 判断归属与新旧。

## 3. EnvDeviceState

```json
{
  "schema_version": "0.2-env-draft1",
  "type": "state",
  "device_id": "env_node_01",
  "boot_id": "boot-...",
  "seq": 128,
  "uptime_ms": 382901,
  "sensors": {
    "temperature": 24.6,
    "humidity": 55.2
  }
}
```

### 3.1 `sensors.temperature`

- 类型：`number`
- 单位：摄氏度
- 契约范围：`-40 .. 125`

生产者负责把器件原始值转换为摄氏度；不得把 milli、x10 或原始 ADC/I2C 值直接冒充契约值。

### 3.2 `sensors.humidity`

- 类型：`number`
- 单位：相对湿度百分比
- 契约范围：`0 .. 100`

生产者负责把内部定点值转换为百分比。

## 4. EnvDeviceEvent

```json
{
  "schema_version": "0.2-env-draft1",
  "type": "event",
  "device_id": "env_node_01",
  "boot_id": "boot-...",
  "seq": 129,
  "uptime_ms": 387901,
  "name": "temperature_changed",
  "data": { "from": 24.6, "to": 25.1 }
}
```

允许的事件：

- `temperature_changed`
- `humidity_changed`

事件阈值和去抖策略属于设备配置，不在契约中固定。

## 5. 在线与新鲜度

`EnvDeviceState` 不携带 `online`。Gateway 按最后一次合法状态的接收时间计算 `ONLINE/STALE/OFFLINE`。Agent 不得把 `STALE` 数据作为当前环境事实或自治依据。

## 6. 命令

当前 profile 只读，不定义设备命令。未来新增执行器或配置命令时必须进行版本化与跨层传播分析。

## 7. Transport Profile 要求

如果节点通过桥接链路接入，Transport Profile 必须另外固定：

- 设备归属与物理绑定；
- 线格式、版本、长度、大小端和完整性校验；
- 每设备独立的 `boot_id/seq` 去重状态；
- 断链、队列溢出和陈旧状态处理；
- 最大帧长和底层 MTU；
- 重连与失败隔离。

桥接实现把底层帧转换为本契约 JSON；本契约本身不规定 SLE 方向或 API。

## 8. Agent 边界

Product Agent 通过 Gateway Adapter 获取异构快照，不直连传感器、SLE 或 IoTDA。计划中的通用工具为 `get_env_state(device_id)`；只有 Gateway 返回通过 Schema 校验且新鲜的快照时，结果才可作为当前事实。

## 9. 冻结条件

从 DRAFT 升为 RC 前至少需要：

1. JSON Schema 与生产者/消费者测试一致；
2. Gateway 真实 Runtime/API 按 `schema_version` 分流；
3. Cangjie Agent Adapter 与 Tool 进入正式构建并通过集成测试；
4. 至少一个具体 Device Manifest 明确绑定该契约；
5. 未完成的云、烧录和实体门保持 `NOT_RUN/UNKNOWN`，不由软件测试替代。
