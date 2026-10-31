# 系统架构

2026-10-26 自然对话增量：`DialogueFlow` 连接本地受限理解/显式 MaaS 或 AgentArts 适配器，
模型输出 Grounded Proposal / Scene Decision，后端核对来源和范围；用户核对后写入短期会话条件、
反馈或待确认规律。继续由原解释器、Policy 和 Product Agent 处理计划与设备授权。条件确认和设备授权
分别属于不同任务，`next_task_id` 只供恢复/查询。MaaS DeepSeek V4.1 Flash 固定用例已实测，
Harmony 与实体融合未完成；下方早期本地能力限制按原日期理解。

2026-10-26 本地应用继续扩展：`MemoryStore` 以幂等新表保存经历/明确反馈、候选规律和双向约定；
`policy` 根据用户本次明确条件执行三态检索，约束冲突冻结计划，授权前重算来源/版本。
`app` 保持单写者、先持久化再调用工具，修正以新任务重校验/授权，未知停止且不重放。
Web 与图谱消费同一持久化任务、事件和来源引用；关系不会共享私人记忆或扩大设备权限。
此层当前只支持有界本地规则、一个显式布尔条件和二人约定，Harmony/真实模型融合仍待验收。

2026-10-25 应用层增量：新增 `tools/finals_semantic_bridge.py --personalized` 作为个性化
入口，负责服务端用户身份、场景记忆、受限计划及 Web 依据展示。动作执行边界仍是
`个性化应用 → 仓颉 Product Agent 四接口 → Gateway → IoTDA / 设备`；Python 不取代仓颉
执行内核。当前为本地软件 E1，默认无设备预览；AgentArts 仅适配器与软件 fixture，真实调用、
平台原生记忆、openJiuwen、Harmony 新页面、云部署与新实体闭环均未验收。
应用增量契约见 [`contracts/personalization-service-contract.md`](contracts/personalization-service-contract.md)。

## 正式运行时拓扑

产品主链路固定为：

```text
用户
↕
Harmony / OpenHarmony 应用
↕ 用户请求、授权、任务状态与事件
Product Agent
↕ Device Tool / RealGatewayAdapter
Gateway
↕ IoTDA 协议与设备通道
IoTDA / 实体设备
```

设备状态和事件沿相反方向返回：`设备 → IoTDA → Gateway → Agent → Harmony / OpenHarmony`。
Harmony / OpenHarmony 正式应用只连接 Agent 的应用服务边界，不直接调用 Gateway 的设备状态、
事件或命令接口，也不持有 Gateway Token、IoTDA 凭据或设备 Secret。人工诊断工具可以
只读访问 Gateway，但该路径不是产品主链路，也不能作为 E5 的界面闭环证据。

Agent 与 Gateway 可以部署在同一主机或不同受信主机上；部署位置不改变上述逻辑边界。
当前仓库已有 `0.1-draft1` Harmony/OpenHarmony—Product Agent 契约、正式 Cangjie HTTP
服务和完整 Harmony Stage/HAP 工程。页面静态边界、ArkTS 类型检查和 unsigned HAP
构建已达到 E1；契约仍未冻结，HAP 也尚未签名、安装、完成真机网络互操作或实体 E2E，
因此该段只能声明为软件部分成立，不能视为产品闭环完成。

## 产品闭环

```text
用户通过 OpenHarmony 提交指令或授权
→ Product Agent
→ Context Planner
→ 权限与设备能力校验
→ Tool / Skill 选择
→ Gateway → IoTDA / 真实端云链路
→ 实体设备执行
→ 状态回读与独立验证
→ Gateway → Product Agent
→ OpenHarmony 展示任务状态、真实回读与执行轨迹
→ 事件与记忆更新
```

真实环境事件从设备经 IoTDA、Gateway 进入 Agent，再由 Agent 决定是否规划动作并向
OpenHarmony 推送状态或授权请求。明确指令、模糊需求和事件触发都进入同一 Agent
运行时，但决策策略不同：明确指令强调忠实执行；模糊需求强调上下文和澄清；自治
事件强调授权、新鲜度、冷却和安全降级。

## 模块边界

### Hardware

负责真实输入、执行、板间通信、固件身份、心跳和状态上报。硬件模块必须提供可观察协议，不能只靠肉眼或 UI 判断。

### Product Agent

负责向 OpenHarmony 暴露应用服务边界，并完成目标理解、设备选择、动作规划、权限判断、
工具调用、结果验证和失败重规划。它不是关键词映射器，也不应被固定流程提示词替代。
OpenHarmony 的控制请求必须先进入 Agent，不能绕过 Planner、Policy、Tool 和回读验证。

### OpenHarmony

负责人机交互、授权确认、任务状态、设备状态和执行轨迹展示。它只依赖 Agent 的应用
服务接口，不依赖 Gateway URL、IoTDA API、MQTT Topic 或设备凭据。界面状态必须来自
Agent 返回的真实回读和验证结果，不能把请求受理当成执行完成。

### Cloud / Gateway

负责 Agent 面向设备的 Tool 传输边界、真实设备链路、在线状态、命令和属性回读。
Gateway 不承担正式产品的人机交互入口；IoTDA accepted 只表示请求被接收，不构成实体
成功证据。

### Engineering Harness

Codex、CodeArts 和仓库脚本属于开发期 Harness。它们可以修改、构建和部署代码，但必须独立检查 Diff、Build/Test、固件身份和实物结果。

开发控制链与产品运行链相互独立：

```text
用户 / 主监督 Agent
→ EngineeringTask + 当前仓库事实
→ CodeArts Rule / Skill
→ Patch
→ Validator / Build / Test / 独立 Git 证据
→ EngineeringResult / Engineering Memory
```

这条链负责“如何开发和验证设备能力”，不能替代 Product Agent，也不能从 Harmony 绕过
Product Agent 直连 Gateway。R3 云写和 R4 串口、烧录、复位或实体操作必须由单独、精确
绑定的授权门控制；离线 Change Plan 或 Preflight 只是申请授权前的材料，不是执行许可。

未来执行闭环固定为：`Task / Manifest → apply=false Plan / Preflight → Agent 签发且一次性消费的 AuthorizationGrant → 受控执行 → ExecutionReceipt`。在 Grant/Receipt 尚未实现前，Harness 必须 fail closed。

## Agent 内核

建议保持以下可替换组件：

- `Bootstrap Context`：只加载任务所需的最小事实。
- `Context Planner`：决定还需检索哪些设备、能力和历史。
- `Task Planner / Graph`：生成有依赖、检查点和失败边界的步骤。
- `Tool Registry`：声明工具输入、输出、风险和验证方法。
- `Failure Router / Replanner`：区分可重试、需降级、需人工介入和不可恢复失败。
- `Memory Pipeline`：只保存有来源、时间和作用域的语义事件，不保存凭据。

## 统一状态语义

- `TARGET`：目标设计，尚未证明。
- `PARTIAL`：有代码或局部证据，但闭环未完成。
- `VERIFIED`：在声明的范围和证据等级内已复核。
- `UNKNOWN`：当前无法确认。
- `FAILED`：执行或验证明确失败。
- `DEPRECATED`：不再作为比赛主线。

状态必须带验证范围。路径存在、历史成功和当前实体成功不能互相替代。
