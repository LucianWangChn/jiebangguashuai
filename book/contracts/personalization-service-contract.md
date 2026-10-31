# 个性化应用边界 v0.11-draft1

## 0.11：用户确认的新多设备习惯（2026-10-28，已发布ECS）

scene 为兼容联合：原 name/start/end/reply_style 灯光场景保持不变；新增 household 场景严格包含
type=household、name、trigger、actions、reply_style。actions 是当前 active 目录中1–30台唯一设备及其
已声明 change（power/settings），不含任意代码、设备发现、网络请求或新权限。参数再经过运行期目录校验。
例如“养成一个习惯，每次我回家就打开客厅灯，空调调到26摄氏度，打开音响开始放音乐”创建独立回家草案，
不要求选择旧阅读场景。空调开启属于明确展示的候选内容；音响仅为虚拟开关/音乐模式，不代表真实媒体播放。

routine_memory 的 PENDING_CONFIRMATION 只确认长期保存，不控制设备。已确认后“我回家了/我到家啦/进入回家场景”
创建 appliance_action，逐项检查身份范围、习惯版本、状态版本和共同约定，PENDING_AUTHORIZATION 再单独授权。
动作批次作为一套计划，任一已确认约束触发/未知会暂停整套计划；取消、失效、断线及UNKNOWN不自动重放。
同请求不同文字/习惯版本不复用旧结果；房间只允许在同一句明确动作之间承接。歧义、否定、引语、假设、
目录外动作均不部分保存。自然语言仍为有限规则，当前条件领域仍是 other_resting，并非一般多人推理。

多设备任务来源、动作、授权、虚拟回读写入同一 owner 经历；scene/step/episode/graph 的增量形状见Schema。
网页支持多设备摘要、原句编辑、调用、显式反馈、停用/删除；多设备本次纠正暂需重新说明目标，不借旧灯光纠正路径。
非虚拟模式不启用 household 教学；既有 Product Agent、Gateway、IoTDA、Harmony传输、物理Manifest均不变。

独立示例采集运行真实软件教学、确认、计划、授权、回读及显式反馈：3个虚构住户、18场景、1000组，
1009经历（1000组加9条规律来源）、9规律（6确认/3候选）、6双方关系、12约定（6双方/6待另一方）、
22目标、12约束、9表达。投影1000经历并保留规律来源，完整累计数独立；来源只读，与真实住户数据库隔离。
日期为虚构2026-10-01至24日，captured_at为实际采集时间。成功、取消和待补充均保留，不冒充全部动作成功。
本轮模型调用0，脚本模拟不等于训练/通用准确率。默认40节点，分类和住户均衡，可筛选搜索缩放，类型筛选重新排布。

## 0.10：意图区分与对话来源

本地规则将明确的本次设备控制、已确认场景调用、长期保存意图和闲聊分开。裸“改成”、一般“以后再聊”、
无目标的“今天…”不能单独创建习惯；长期保存仍须明确目标并独立确认。已知场景的完整调用句不把场景名中的
“休息”当成他人当前状态；同句另有他人状态、疑问或假设时仍走原条件核对。有限规则不代表通用模型理解。

相关 action/memory/dialogue/forget 任务增加可选 provenance；只在输入边界记录实际文字与服务端 captured_at，
不建立任意闲聊全文库。派生请求标 DERIVED_REQUEST 并绑定 origin_task_id，不能当成用户原话。episode 复制同一份来源，授权和回读
不重写 captured_at。历史记录缺来源时不补写原话或原始日期；updated_at 只能显示为记录更新时间。
删除经历清除源任务与派生任务的 provenance；删除场景清除相关副本，删除表达关联也清除含该表达的来源副本。

GET /api/v1/memory-graph 可选 source=current（默认）或 simulated，拒绝其他来源、重复 source、任意 owner/path。
current 仍按登录身份隔离。simulated 只读展示维护者预先生成的独立示例投影，不影响当前住户场景、经验、条件
或授权；未安装时503 EXAMPLES_UNAVAILABLE。图中 dataset 标明 CURRENT_RESIDENT 或 SIMULATED。
示例生成工具在全新 ignored 输出目录运行真实软件教学、确认、授权、执行与回读，不回填旧1000组数据。
模拟来源明确标 SIMULATED_DIALOGUE，simulated_at 是虚构情境时间，captured_at 是真实采集时间，二者分开展示。
HTTP 请求不得填写 provenance 或模拟元数据；只有离线采集入口可以传递经过校验的内部模拟标记。
节点的 provenance/recorded_at 和 dataset 均为新增可选字段，形状以 personalization.schema.json 为准。

## 累计计数与来源投影增量（2026-10-27）

GET /api/v1/experiences 对当前身份返回 episodes、rules、episode_count、returned_episode_count；
列表默认最近100条，总数另计，全部按owner过滤。内部图谱最多最近1000条经历。
GET /api/v1/memory-graph 增加 episode_count 与 projected_episode_count；两者不能混称。
Canonical Schema的learning与memory_graph同步；派生字段不授予权限，模拟节点可追溯原任务。
策略依据按owner/scene单独检索带反馈来源，不复用展示分页；任务自身写入不能改变其依据。
真实来源修改/删除、关系变化和过期仍需重验和独立授权。

## 0.9 增量：显式本机虚拟执行域

增加 execution_mode=virtual_home 与独立虚拟灯光/开发任务分派。既有记忆、场景、对话和正式 Product Agent 边界保持兼容；
虚拟来源明确为 SIMULATED，不扩展物理设备契约。新接口、任务种类、开发确认和来源语义见
[虚拟家庭契约](virtual-home-service-contract.md)及[Schema](virtual-home.schema.json)。
原模式默认不变，旧客户端未消费新家庭 UI；HarmonyOS 6 仍待接入。

状态：DRAFT。本地软件能力与真实云端、设备证据分开验收。

## v0.8：休息条件的范围与时态核对

字段形状保持兼容，仍仅支持other_resting三态，不增加成员身份、硬件或新条件。
本次事实提案区分本人、个别人和整体范围：自己或个别人醒了不能推出无人休息；
明确其他人休息可提出true；明确无人休息或整体都醒着可提出false，均待用户核对。
并存的整体否定与他人休息陈述、仅过去状态或来源范围不明时，保留UNKNOWN并澄清，不能靠截短原话绕过。
本人醒了但室友仍在休息时，个人状态不抵消他人休息。明确前后时态可排除过去分句，未能可靠判断时询问。
旧出门候选仅保留原有带“出门不等于无人休息”的明确核对，不把离家推测作为直接事实。
新状态用统一词表在理解器调用前停用旧条件，包括醒着/未睡等表达；服务失败也不沿用旧确认。
状态范围不足的核对可保留明确本次场景请求，但假设、将来和取消不产生延后动作，确认理解不授予动作权限。
这些是有限语法和候选审查，不能宣称完整人物消歧、任意时态或统计泛化准确率。

## v0.7：有来源的语义选项承接

理解器可在原八字段外返回可选 `selection`（未使用时null，旧八字段仍兼容）。
`operation=select` 时必须为 `{label, quote}`：label逐字匹配当前后端选项，quote为本句1–200字连续原话；
明确回答当前问题但尚未选定时，label可为null，后端保留原问题；普通clarify或新话题不保留旧问题。
其余事实、目标、反馈、原因、场景决策必须为空，scope为unknown。模型不接触选项ID或来源任务ID。
选择只限同账号/会话最新有效问题，重复检查设备、场景版本及原有效期，策略选项沿用原策略与条件来源检查。
目标/保存范围选择沿用独立计划/记忆草案；条件选择仍待事实确认；均不继承动作授权或直接改长期习惯。
明确当前状态仍先使旧条件失效，不因语义选项而豁免；旧策略来源失效时重新说明需求。

后端支持当前选项的完整序数短答（第一个/第二项/第N个，1–20），序号仅对应当前顺序，不能指定历史任务。
含否定、多个选择、疑问、假设或新目标的表达不能按序数直接执行。模型拿不准时保持当前有效问题与选项，
不把含糊回答改成默认目标，不续期；新话题、版本/设备变化、过期、取消后不承接旧选项。
当前问题的自然回答含引号时，后端先保留问题要求明确选择，独立提案校验也拒绝引用选择；这包括保守拒绝部分带引号的第一人称回答。
场景选择仅确定场景引用，不把场景名中的休息词当作当前事实；其他选项不能夹带状态来跳过事实核对。
语义判断仍是受限候选，错误可以回退为澄清；固定对照测试不是通用准确率。

## v0.6：有依据的冲突解释与本次修正

当前开发仍是智能体本身。后续客户端改为华为 HarmonyOS 6 平板，联动目标改为云端虚拟家庭；
两者仅为用户确定的后续方向，本版本不实现平板接线、云部署或虚拟设备，也不改历史硬件证据。

检索记录增加可选 reason_code：TARGET_DIFFERS、CONDITION_DIFFERS、MISSING_CONDITION、
CONFIRMED_MATCH、UNCONFIRMED_REFERENCE。仅来自本次服务端检索比较，不包含模型隐藏推理。
约束冻结的任务可含 kind=policy 的 clarification，选项由后端生成：review_condition、once_off、cancel。
未知条件仅提供核对/取消；已明确匹配且原目标为ON时，只有OFF未被其他已确认约束阻挡才提供
「本次改为关灯」，并说明会偏离原目标。AUTO不作为避免打扰的默认替代，候选不保证满足完整用户目标。

选项仍绑定当前账号/会话/场景版本、原有效期及策略指纹；修正只产生独立未授权计划，重新检索
全部关系约定。原条件来源变化、策略变更、删除或过期时拒绝旧选项。事实核对不得覆盖确认来源。
requested_goal 可选增加 target=ON/OFF/AUTO，用于保留已存在的受阻请求；只在明确引用当前受阻
请求时建立，不从旧历史、取消目标或假设创造新请求。条件确认后生成的子任务不继承决定。
删除经历/关系会清理派生的策略选项与依据。

## v0.5 增量：暂停、恢复与言语意图

请求保持兼容，可选增加 `resume_from`（本会话最新暂停回复的 request_id）。使用它时 text 必须为
「继续刚才的安排」，用于绑定页面恢复按钮；过期、旧卡片、跨用户/会话或设备变化均拒绝。
响应可增加 `continuation`：`{state: PAUSED|CANCELLED,
source_task_id: string|null, expires_at: integer}`。它只是本账号、本会话的短期目标引用，
只允许指向原澄清或尚未执行的动作候选，不保存自由聊天原文或授权决定；有效期不超过来源任务。
暂停和插入明确的功能/依据问题会冻结旧待执行计划。显式恢复会重新展示澄清或生成独立新计划，
重新检查用户、会话、设备、记忆版本、条件来源与当前策略，不继承旧授权或延长来源有效期。
已执行、失败、UNKNOWN、过期、删除或版本变化的目标不能恢复；取消后“继续”不复活旧计划。
新话题或新目标会替代暂停引用，不能依赖扫描历史记录猜测用户要恢复哪一个。

“我只是问问”属于讨论意图，不生成设备计划；停止/否定不能推导相反动作。
“不是关灯，是恢复自动”只产生需核对的修正，复用原有修正预算与 UNKNOWN 停止边界。
休息状态澄清可携带后端 `requested_goal: {scene_id, version}`，仅在原话明确要求准备已知场景时建立；
核对条件后继续生成该场景的独立候选，不丢弃原请求，也不由假设建立当前事实。
删除场景或来源经历时同时清理暂停引用和派生目标；结构化模型摘要不是事实或授权来源。

理解提案保持原有八字段，operation 增加 `pause / resume / cancel / question` 四个候选意图，
这些操作其余字段必须为空、scope=unknown。模型不能填充目标引用、旧授权、新事实或后台任务 ID；
后端独立查找本会话有效目标。模型误解可能导致多余澄清或错误候选，不能视为执行证据；
恢复仍须重新检查版本、条件、策略和独立授权。

## 角色与传播范围

`Harmony / Web → 个性化应用服务 → Product Agent 四接口 → Gateway → IoTDA / 设备`。
个性化应用负责用户隔离、场景记忆和受限计划；仓颉 Product Agent 继续负责动作授权、
Planner / Policy / Tool 和回读。Python 服务不得伪造 Gateway 状态或取代仓颉执行内核。
本契约是应用层增量，不更改 Device Contract、固件、IoTDA 模型或既有四接口请求形状。

公开入口沿用 `tools/finals_semantic_bridge.py --personalized`。不加该开关保留旧决赛入口。
新 Web 页面由同一服务提供；现有 HAP 未新增记忆管理 UI，不据此声称真机部署完成。

## 身份与模式

除健康检查及静态页面外，业务接口要求 Bearer Token。服务端把 Token 映射成稳定用户，
客户端的 `principal` 只能与该身份相同；设备范围也由服务端配置，不能由模型扩大。
不同用户的场景、会话、任务均隔离。无权访问与不存在统一返回 404。

默认 `preview` 只监听环回地址，不连接 Product Agent，不产生设备快照和实体执行结果。
预览账号仅用于本机体验，页面明确标识“本地规则 / 设备未连接”。真实执行模式要求独立
用户身份配置及独立上游 Token，禁止复用本地体验账号。当前服务不是互联网生产身份系统。

## 数据与请求

场景结构见 `personalization.schema.json`：名称、开始目标 ON/OFF/AUTO、结束行为
AUTO/ASK/UNCHANGED、回复风格 brief/normal。不接受任意代码、URL、工具名或设备标识。
结束行为只在用户明确结束场景后解释，不运行隐式后台动作。

每条记忆绑定用户、稳定 ID、版本、启用状态、确认来源、创建和更新时间。
明确教学/纠正生成待确认草案，用户确认后事务保存；临时覆盖不写入长期偏好。
模型仅提出候选，后端负责验证和提交。删除清理场景、关联会话及缓存任务内的个人内容，
保留不含原文的操作类型记录；不宣称磁盘介质或外部备份已安全擦除。

## HTTP

| 方法 | 路径 | 内容 |
|---|---|---|
| GET | /health | 模式、规划器，不泄露密钥或用户数据 |
| GET | /api/v1/me | 当前身份和允许的设备范围 |
| GET | /api/v1/memories | 当前用户场景 |
| GET | /api/v1/memory-graph | 当前用户场景、表达、目标与约束的真实关系投影 |
| DELETE | /api/v1/memories/{id} | 删除并失效关联待执行计划 |
| PATCH | /api/v1/memories/{id} | expected_version + enabled；乐观并发控制 |
| POST | /api/v1/memories/{id}/aliases | phrase + expected_version，确认新增表达→场景关联 |
| DELETE | /api/v1/memories/{id}/aliases | phrase + expected_version，删除这条表达关联 |
| POST | /api/v1/requests | request_id、session_id、text；device_id/principal 可选 |
| POST | /api/v1/authorizations | request_id、approved；principal 可选 |
| GET | /api/v1/tasks?request_id=… | 仅查询当前用户任务 |
| GET | /api/v1/snapshot?device_id=… | 仅真实模式且在授权设备范围内 |

请求限制：正文不超过 16 KiB，文本 1–2000 字符，ID 为 1–128 位安全字符，
每用户最多 50 个场景；会话上下文 30 分钟有效，待确认计划 5 分钟过期。
查询不延长计划有效期。Origin/Host 检查、无 CORS、响应 no-store；Token 不放 URL、日志或浏览器持久存储。

Task 保留既有 request_id/device_id/status/detail/outcome/snapshot 字段，新增
kind、plan、memory、trace、planner、execution_mode、expires_at。
新增 status `PENDING_CONFIRMATION` 只用于记忆草案；动作仍使用 `PENDING_AUTHORIZATION`。
trace 仅记录实际完成的检查、采用的记忆和工具结果，不输出模型内部推理。

## 可编辑记忆图谱

图谱是上述结构化记忆的派生视图，不是模型权重、神经元或内部推理。
节点包含当前用户、场景、关联表达、开始目标、结束约束及回复风格；边类型为
OWNS / TRIGGERS / START_TARGET / END_BEHAVIOR / REPLY_STYLE。
只有 TRIGGERS 可直接增删；其他目标关系需通过场景草案确认修改，不能绘制任意权限或设备路径。
高亮仅由实际读取/确认的 task.memory 或成功的关联编辑响应触发，不以假执行、定时动画驱动。

每场景最多 8 条、每条 2–60 字符的表达关联。同用户内表达不能重复或与场景名冲突，
命中多个场景时澄清；不允许将管理、否定、授权指令设成关联表达。
增删关联会提升场景版本，使旧待执行计划失效；删除场景清理全部表达及缓存任务里的旧关联内容。
关联只改变匹配，不授予执行权限；用户隔离、预览不执行及原有授权/回读门均保持。

## 幂等与执行

同用户同 request_id 同正文返回原任务，不同正文返回 409。任务在持久化执行占位后才触达上游。
拒绝/过期/记忆版本变化/设备离线时不得执行。新请求使同会话尚未执行的旧计划失效。
执行中请求不能被伪装成已取消或自动回滚。启动时把中断的执行标为 UNKNOWN，不重放。

预览计划只生成 NEEDS_INPUT 与“设备未连接”，不返回实体 SUCCESS。
真实模式把受限步骤逐条转换为既有 Product Agent 精确自然语言请求，经独立授权接口执行。
每个子步骤稳定 request_id；FAILED/UNKNOWN 时停止后续步骤，不盲目重试或自动回滚。
上游 SUCCESS 必须带 ONLINE reported-state 回读且符合目标；HTTP accepted/ACK 本身不够。

## 云端规划

AgentArts 适配器采用已发布 Runtime Invoke API，需配置精确 HTTPS 调用地址和凭据。
返回值必须符合受限 Decision Schema。失败明确显示不可用，不静默冒充云端智能体。
本地规则解析器是离线、受限语法的体验模式；软件测试或 HTTP fixture 不等于真实 AgentArts 调用。

## 验收

覆盖：现场教学、确认、跨进程恢复、改写调用、临时例外、永久纠正、遗忘、停用、
多用户隔离、旧版本授权拒绝、重复请求/授权、断线 UNKNOWN、重启不重放、恶意模型输出拒绝。
云端、HAP、真实 Gateway 和实体操作逐门记录 NOT_RUN，不能从本地测试提升为 E3–E5。

## 经历、条件与双向约定（v0.2 增量）

兼容旧请求；Decision 根 Schema 仍只接受原五个字段，云端模型不能生成条件事实、关系或授权。
新增定义统一在 `personalization.schema.json.$defs`。生产者为 app/store/learning/policy，消费者为
同服务 Web、任务查询与图谱；现行 Harmony 未接入这些新对象。Device Contract、IoTDA、Gateway
和 Product Agent 四接口形状不变，新增本地约束在调用四接口之前和动作授权时执行。

| 方法 | 路径 | 请求或响应 |
|---|---|---|
| POST | /api/v1/requests | 兼容新增 conditions：只接受 other_resting=true/false/null；省略视为未知 |
| GET | /api/v1/experiences | 当前身份最近 100 个 Episode（含可空 Feedback）及全部候选/确认规律 |
| POST | /api/v1/feedback | feedback_request：原任务、accept/reject/correct、可空明确原因、条件、是否提出候选 |
| POST | /api/v1/experience-rules/{id}/confirmation | expected_version、approved；仅候选可确认/放弃 |
| DELETE | /api/v1/experiences/{task_id} | 删除经历、反馈、派生规律及任务检索副本，失效待执行计划 |
| GET / POST | /api/v1/relationships | 当前成员可见关系列表 / 提议关系；双方身份必须来自部署配置 |
| POST | /api/v1/relationships/{id}/confirmation | 当前成员确认，expected_version；不能代替另一成员确认 |
| POST | /api/v1/relationships/{id}/agreements | blocked_target + conditions；仅有效且双方确认的关系可提议 |
| POST | /api/v1/agreements/{id}/confirmation | 当前成员确认该约定，expected_version |
| DELETE | /api/v1/relationships/{id} | 任一成员撤销双方关系及全部约定、派生引用和待执行计划 |
| POST | /api/v1/corrections | correction_request：旧任务、新 request_id、新明确文本和本次条件 |

Episode 来自真实软件任务，包含会话/场景版本、本次用户明确填写的条件及时间、候选步骤、
授权决定、逐步工具结果和快照、状态与模式。preview 只证明生成了计划；拒绝、失败、UNKNOWN
不会重写为 SUCCESS。已有数据表以幂等建表扩展，既有场景、会话、别名和审计保留；不从旧日志
补出反馈或关系。终态事件只在实际持久化变更时产生，event_id 与递增 sequence 可去重；GET 不产生动作。

同一经历只接受一份不可变反馈，相同正文幂等，不同反馈 409；可删除经历后重新开展任务。
reason=null 明确表示未知，不从称谓或条件补原因。reject/correct 撤销尚未执行的旧计划；成功或
未知任务的历史结果保留。候选规律必须有明确布尔条件，且经独立版本确认后才产生“同条件同目标先询问”
约束；次数累积不能代替确认。原经历/未确认候选仅参考，不自动限制后续动作。当前不支持自动泛化原因、
向量学习、任意条件或模型推断的关系。

检索按当前 owner、场景与目标；明确条件 MATCH / EXCLUDED / UNKNOWN。已确认规律/双方约定
在 MATCH 或 UNKNOWN 时冻结候选动作并澄清；EXCLUDED 不阻碍当前计划。未知且未声明的条件不能
由自然语言或模型偷偷补全。本次条件最多随 5 分钟任务有效，网页发送后和新会话均重置；新请求重新声明。
每条 RetrievalUse 保存 source_id、类型、版本、条件状态与采用/排除决定。授权前重算策略摘要，
来源新增/删除/确认、关系过期、记忆版本变化都会使旧计划不可用，不继承旧授权。

关系类型限室友/家人/同事，源为成员明确陈述，两个成员分别确认；有效期 60 秒到 30 天。
真实模式只允许绑定双方部署范围内的同一设备；preview 只允许空设备，不能扩大设备范围。
共同约定只分享本条条件与“先询问”约束，不分享任何一方场景/经历/原因。关系绑定共同设备影响范围，
即使请求不显式选择该关系，也不能绕过该设备上双方确认的约定。当前二人模型不支持组织管理员、任意多人
权限或自动识别现实关系。过期关系可见但不进入策略；撤销立即删除共同约定及引用，双方未执行计划失效。

修正最多两轮，检测重复文本/条件签名；先冻结旧计划，再生成独立任务、重新检查和授权。
工具失败/回读不符/未知停止后续步骤，保存实际结果；不会自动重试、回滚或把重新规划说成设备已修好。
EXECUTING/UNKNOWN/SUCCESS/FAILED 原任务不允许通过修正接口重放；UNKNOWN 保留原任务查证。
任务增加 events、retrieval、corrections、conditions/condition_at、executable、policy_token、tool_results；
图谱增加 HAS_EPISODE / HAS_RULE / PARTICIPATES / HAS_AGREEMENT。新增边均不可拖动改权限；
高亮来自实际检索引用。图谱只显示最近 8 个经历和最多 8 段关系，其他可从列表/原任务核查。

删除经历使用无内容 tombstone 阻止旧任务再保存时复活该经历；删除场景同时清除其经历、反馈、
规律、图谱派生数据与任务内副本。只保留请求哈希和无原文操作记录，不承诺介质或备份擦除。

## 自然对话、模型与临时条件（v0.3 增量）

新请求兼容增加 `reply_to`，只能引用当前 owner、同一 session 的 action；默认引用该会话 30 分钟内
最近且未删除的 action。MaaS/AgentArts 理解层输入仅当前文本、当前账号可见场景/表达、当前场景、
上次任务的目标/状态/反馈条件；不传 Token、设备 ID、私人原始经历、其他账号记录或隐藏推理。
模型输出独立 `dialogue_proposal`，旧五字段 Decision 根 Schema 不放宽；输出不能包含工具、授权、URL
或实体成功结论。所有原话 quote 必须在当前文本中；目标须明确且不被否定；原因必须来自明确因果表述。

`condition/feedback/correction/rule` 先生成 `kind=dialogue, status=PENDING_CONFIRMATION`，
`task.dialogue` 保留待核对解释、原话、来源任务和后续文本。`pass` 可附原 Decision 结构的
`scene_decision`，由原 `_interpret` 重新检查名称、长期意图、版本、目标、约束和权限；不能直接执行。
新场景名称必须见于用户教学原话。未知、假设、引用、疑问、接口错误或不支持输出均停在 NEEDS_INPUT，
不自动重试或冒充已降级为真实模型成功。

自然语言确认只接受明确短句，并只确认当前会话仍有效的 pending dialogue；不能确认设备动作或旧记忆
草案。`POST /authorizations` 继续使用明确 request_id；确认条件不复用为设备授权。条件与动作混合请求
先核对条件，再以独立稳定 ID 生成子任务，通过 `next_task_id` 查询；新任务不继承 decision。前端只 GET
子任务，不因显示/恢复触发动作。其他新请求照常使本会话旧未执行计划失效。

临时事实表 `dialogue_conditions` 幂等创建，按 owner/session/scene 绑定来源与确认时间，最多 5 分钟。
在用户核对之前不进入策略；新状态或疑问先撤销本会话旧事实。后续请求只有未显式提供该条件时才采用
仍有效的确认记录；显式 null 保持未知。GET 或任务使用不刷新有效期。新会话、其他用户和其他场景
不继承；过期、来源变化及记忆版本变化在授权前再次检查。出门的代词指代不明确时，允许澄清或提出
待用户核对的“当前无人休息”候选，绝不直接记录为已知事实或建立另一人的账号身份。

拒绝与原因经核对后写入原有 Feedback：未用明确因果表达说明原因时为 null/UNKNOWN；一次拒绝不成为
永久规则。后续“以后这种情况先询问”只能引用该任务已有、条件明确的拒绝/纠正反馈，再经确认形成规律；
没有条件不猜测「这种情况」。临时纠正冻结旧计划、走原两轮预算并创建新动作授权；长期修改仍为原场景
记忆草案。EXECUTING/UNKNOWN/SUCCESS/FAILED 的原动作不能经纠正接口重放。

删除场景同时清理临时事实、对话解释/原话及任务副本。删除经历清理派生规则、反馈理解和其来源的临时条件，
不删除独立会话条件。原 tombstone、幂等、失效和 UNKNOWN 边界继续有效。

### MaaS 调用与明确启用

`--understanding maas` 启用华为云 MaaS V2，默认用户指定的 `deepseek-v4.1-flash`；默认 CLI 仍为
`local_rules`。真实模型不是本地规则的别名。`JBG_MAAS_API_KEY` 只经进程环境注入，
`JBG_MAAS_MODEL` 可指定实际已开通模型；`JBG_MAAS_CHAT_URL` 只接受明确列出的官方贵阳/香港 HTTPS
V2 地址。拒绝系统代理、重定向和不安全 TLS；不使用厂商示例中的 verify=false。
关闭可关闭的思考，输出上限 768，30 秒超时，不发送 tools；只读取完整 stop 的 assistant.content JSON，
忽略 reasoning_content，不暴露服务响应原文或凭据。鉴权失败、模型未开通、限流和格式错误不自动换模型。
CLI 构造客户端后清除自身环境副本，客户端在服务生命周期内保留调用所需的内存副本；不声称物理内存擦除。

`demo/start_personalized.ps1 -Understanding maas` 缺少密钥时隐藏输入；不写文件，不使用命令行密钥参数。
该选择表示允许当前文字和当前账号场景发给 MaaS；页面显式展示模型模式与云端处理说明。
AgentArts 仍可显式 `--understanding agentarts`，需要独立工作流配置 `JBG_DIALOGUE_AGENTARTS_*`，输入
`query` 与 `dialogue_context`，输出同一 proposal。其真实服务仍未验收。

协议参考：[MaaS V2](https://support.huaweicloud.com/model-call-maas/model-call-019.html)、
[错误码](https://support.huaweicloud.com/api-maas/ErrorCode.html)、
[AgentArts InvokeRuntime](https://support.huaweicloud.com/api-agentarts/InvokeRuntime.html)。
真实 MaaS 测试证明当轮调用与固定用例，不能外推平台原生记忆、任意自然语言、Harmony、IoTDA 或实体闭环。
## v0.4 增量：有来源的多轮澄清

`POST /api/v1/requests` 可选增加 `clarification: {request_id, option_id}`，表示选择同账号、
同会话最新一条未过期澄清的选项。`text` 必须等于该选项的显示标签；未知字段、过期、已被新请求
替代、跨用户、跨会话或记忆版本变化均拒绝。相同 request_id 与相同内容仍幂等。

响应可包含 `clarification: {kind, target, source_task_id, options:[{id,label}]}`。
kind 为 `scope / target / scene / condition`；target 仅为 ON/OFF/AUTO 或 null。
选项由后端按当前已保存场景生成，模型不能创建选项或授权。选择范围/目标/场景只生成新计划或
待确认的长期记忆；选择当前条件只生成待核对理解。每个动作仍需独立授权。
自然语言短答仅在最新澄清可用且唯一匹配选项时承接；新话题不会继承旧澄清。
澄清有效期最多 5 分钟，关联记忆删除、停用或版本变化后不可继续。
选择关联设备必须与父澄清一致；场景列表选择的版本快照由后端 `clarification_versions` 保存。
`GET /api/v1/me` 增加可为 null 的 `understanding_model`，页面显示真实配置名称。

理解器上下文增加 `clarification`（仅选项标签与类型）和 `recent_turns`（最多 6 条、30 分钟内的
后端结构化摘要；不含自由聊天原文、身份、设备标识、授权决定或隐藏推理）。历史摘要仅帮助理解，
不延长当前条件有效期，也不能补充事实或授予权限。删除关联记忆/经历时清除其派生澄清引用。

事实不确定性按事实所在分句检查；“室友在睡觉，能帮我准备阅读吗”中的请求问句不否定前述事实。
假设、引语和状态疑问继续保持未知。调整亮度、色温等未支持能力不得被转换为开关动作。
