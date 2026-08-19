# 06 System Model 规范

## 1. 目的

System Model 是项目当前现实的结构化表示，使产品 Agent、开发 Harness 和两名开发者能够回答：

- 有哪些真实对象；
- 它们如何连接和跨层绑定；
- 能做什么；
- 对应哪些代码、云资源、工具和界面；
- 事实从何而来、是否仍然新鲜；
- 当前证据和成熟度如何；
- 修改一项能力会影响哪些模块。

它不是产品 Agent 的长期记忆替代品，也不是自动相信的静态配置。运行时状态仍需从真实系统读取。

## 2. 对象类型

### PhysicalDevice

板号、型号、序列信息（脱敏）、角色、位置、供电、串口、外围器件、固件版本、当前状态和责任人。

### LogicalDevice

用户可识别名称、房间、IoTDA Device ID 引用、服务、属性、命令和能力范围。

### Connection

源、目标、传输方式、协议、认证引用、心跳周期、超时、数据新鲜度和故障语义。

### RepositoryModule

根路径、模块、语言、构建入口、产物、公共接口、测试和主责。

### Capability

用户价值、触发来源、真实设备依赖、软件依赖、权限等级、验证器、证据等级和成熟状态。

### Evidence

任务、提交、板号、测试类型、产物、日志、回读、实体媒体和结论。

### Binding

Binding 表示两个不同层级对象间经证据确认的对应关系，例如：

```text
PIR 传感器
→ WS63 GPIO
→ 固件驱动与源文件
→ IoTDA Service.Property
→ 产品 Agent Tool
→ OpenHarmony UI 字段
```

Binding 至少包含：

```yaml
id: binding.pir_presence
from_ref: physical.peripheral.pir01
relation: reports_through
through:
  - ref: physical.board.T01.gpio_07
  - ref: repo.ws63.module.pir_driver
  - ref: iotda.service.environment.property.presence
  - ref: tool.home.get_presence
  - ref: ui.home.presence_indicator
status: CURRENT_VERIFIED
provenance: {}
freshness: {}
```

任何一段未知时必须显式写 `UNKNOWN` 或省略并记录 gap，禁止凭命名或经验自动补齐。Binding 用于跨层影响分析：修改属性名、GPIO、固件模块或 Tool Schema 时，Harness 必须查找并检查整条链的消费者、测试和验证器。

## 3. 事实状态与字段级验证

每个易变化对象及其关键字段必须带状态：

- `CURRENT_VERIFIED`：经当前确定性检查、实物或运行结果核验；
- `CURRENT_REPORTED`：由人或旧文档报告，尚未复核；
- `DISCOVERED_UNVERIFIED`：自动发现但尚未确定性校验；
- `PARTIAL`：仅部分存在或只验证了部分字段；
- `TARGET`：目标设计；
- `UNKNOWN`：未知；
- `DEPRECATED`：退出主线。

对象级状态只是摘要，不能覆盖字段差异。例如路径可以是 `CURRENT_VERIFIED`，但构建结果、固件角色和实体运行状态仍可为 `UNKNOWN`。禁止把 `TARGET`、工具存在或历史成功读取成“当前能力已实现”。

上述七个值是机器事实状态的封闭枚举。不得用 `CURRENT_VERIFIED_RUN`、`CURRENT_VERIFIED_PATH` 等拼接字符串表达核验范围；应拆成正交字段，例如：

```yaml
status: CURRENT_VERIFIED
verification_scope: historical_run
evidence_level: E1
```

项目任务、Task Graph 节点和动作验证各自有独立状态命名空间，不属于本枚举，详见第 15 章。

## 4. Provenance：事实从何而来

每项会影响计划、权限、实体执行或完成结论的事实，应记录来源：

```yaml
provenance:
  source_type: physical_observation | command_output | serial_log | cloud_api | git | document | user_report
  source_ref: "可定位的文件、命令、资源或记录引用"
  observed_at: "ISO-8601 时间"
  observer: "人、脚本或工具名称"
  evidence_ref: "可选；证据对象或脱敏产物"
  confidence: 0.0
```

约束：

1. `confidence` 不能把低等级证据升级成高等级事实；
2. 报告中的陈述仍是 `document/user_report`，除非回查原始命令、日志或实物；
3. 涉及凭据时只存引用，不存密钥正文；
4. 由多个来源合并的事实必须保留全部来源或指向聚合证据；
5. `CURRENT_VERIFIED` 必须能追溯到可复核来源。

## 5. Freshness：事实是否仍可用于决策

易变事实还必须描述新鲜度：

```yaml
freshness:
  checked_at: "2026-08-19T18:29:33+08:00"
  valid_for: "PT30S"
  expires_at: "可选；与 valid_for 二选一或同时给出"
  policy: LIVE | SESSION | BUILD_BOUND | HISTORICAL_EVIDENCE | MANUAL_RECHECK
  on_stale: REQUERY | BLOCK | DEGRADE | ASK_USER
```

推荐策略：

- 设备在线、影子、心跳：短有效期，过期后重新查询；
- Git 状态、构建产物：绑定提交、工作树和产物哈希；
- 接线、板卡角色：绑定实物检查和接线版本，变更后失效；
- 历史日志：永久作为“曾发生”的证据，但不能代表当前在线状态；
- 用户偏好：按作用域和保留策略复核。

陈旧事实不得直接驱动 R3 及以上动作。无法刷新时应阻塞、降级或请求用户，而不是静默沿用。

## 6. 更新与一致性规则

1. 事实应只有一个权威字段位置，正文只引用，不复制易变值。
2. 硬件状态由实物检查或运行证据更新。
3. 代码路径必须在工作区实际存在后才标记路径为 `CURRENT_VERIFIED`；这不自动验证代码语义。
4. IoTDA 标识可记录引用，但不得写入密钥。
5. 公共接口变更必须同步契约、Binding、能力映射、消费者和验证器。
6. 自动发现结果在确定性校验前标为 `DISCOVERED_UNVERIFIED`。
7. 同一事实冲突时保留冲突记录，不以“最新写入”自动覆盖高质量证据。
8. 软件设备、仿真设备和真实物理设备必须使用不同类型和证据命名空间。
9. System Model 更新本身必须进入任务 Diff 和评审范围。

## 7. 冲突优先级

```text
现场真实观测与可复现实验
> 当前机器可读事实模型及原始证据
> 已接受接口契约与 ADR
> 本书设计正文
> 当前任务描述
> 旧 README、历史报告和聊天记录
```

安全规则不因低层事实冲突而自动失效；冲突必须记录并调查。

## 8. 首轮盘点要求

首轮盘点必须逐项核实：

- 所有开发板数量、型号、唯一编号和可用性；
- 传感器、执行器、GPIO、接线与供电；
- 可构建固件目标、提交、产物哈希及其真实角色；
- 星闪连接是否在指定实体板间成立；
- Wi-Fi、IoTDA 与实体 Device ID 映射；
- OpenHarmony 应用的真机状态；
- CodeArts 项目、CLI、流水线和执行节点现状；
- 哪些所谓“设备”实际是软件进程；
- 哪些能力只有代码、构建或云端证据，尚无硬件证据；
- 关键 Binding 是否完整，以及每段的 provenance 和 freshness。
