# 本机虚拟家庭与能力开发契约 v1

### 2026-10-28 CLI输入封装兼容与独立重验

真实调度任务首次停止在export绑定门，原失败保留。CLI26.8.8把需求中的双引号转义，
加外层引号后附加固定语言标记；verify_export_binding只接受原直接绑定或这一完整精确封装。
会话ID、目录、当前prompt/nonce和最后completed write字节校验不放宽；未知封装或额外后缀拒绝。
revalidation在原清单门失败之外，允许export绑定门失败；保留initial-verdict并核对原进程退出0，
同一已完成会话经过完整工具/清单/字节归因和实际宿主编译行为子进程重验，不重跑模型、不自动激活。
新增源码和负例测试绑定工程记忆personalization.codearts-quoted-input-needs-exact-envelope-binding，
仅适用已观察的CLI26.8.8，不是通用去引号/去转义规则。


## 2026-10-28 沙盒开发工作台增量（本机，待发布）

GET `/api/v1/development/jobs/{id}/workbench` 按认证owner返回受限的工作区投影，Schema为development_workbench。
在原jobs/activity之外新增：真实请求、CLI公开text/工具输入摘要及输出、宿主阶段、候选文件和独立verification。
不返回reasoning、完整运行时目录、stderr、凭据、机器路径或任意Shell。展示headless CLI公开输出，不是厂商原生TUI/远程桌面。
候选文件在未验收时也可查看，accepted仅表示与已验收源码哈希一致；编译通过、行为通过、确认接入与设备动作授权分别呈现。

POST jobs兼容原请求，增加可选brief（最多1000字），用于brightness或energy_scheduler固定任务内的业务上下文。
brief以引用数据加入真实提示词，不改变工具、路径、纯数据契约与独立验收。请求ID绑定owner/能力/brief；变化须新ID，
其他住户不能覆盖已有ID。服务单写者、失败不自动重跑；刷新GET不启动CLI或验收。确认开始才调用模型与消耗额度。
主示例为已有家庭功率调度候选，覆盖总功率、优先级、连续时段、低价/安静限制、无法安排时延期；不是任意项目开发。

新run在会话/最终write字节/范围核验后，启动独立 `python -B -m tools.personalization.development_verify` 子进程，
最小环境不含CODEARTS/MaaS凭据。实际py_compile生成字节码，不导入或执行候选；行为仍经受限AST解释器。
逐项输入/实际输出、失败断言、源码SHA与子进程退出码持久化。调度当前冻结用例为40（8语义+32固定种子），
另加洗衣机/洗碗机/热水器展示案例1项；旧“41项冻结验收”文档计数与源码漂移，以当前40项为准。
旧亮度会话只有原12项历史验收时明确标注，不事后补造编译/逐项日志。工作区若字节变化，显示报告失效。

前端同屏提供任务输入、CLI会话、只读文件编辑器、宿主验证；运行时1.2秒轮询、无运行时只读刷新，支持历史切换、
跟随输出与展开工作台。响应绑定owner generation/任务/请求序列，切换住户清空；文件/输出全部textContent。
仅固定三类文件可读，拒绝任务目录/候选目录/文件symlink；投影最多200项/8MB原事件，文本分项限长并脱敏。
截断明确显示，不作为完整会话验收；事后完整验收仍独立，CLI权限模式漂移不因此视为OS强隔离。
当前工作台没有多轮CLI续聊、任意命令或原生全屏TUI；新增真实任务须显式确认，发布需当轮R3授权。


## 0.11：多设备习惯与真实开发回放（2026-10-28，已发布ECS）

新增习惯使用原批量计划/独立授权/虚拟回读，不创建物理节点或改变IoTDA模型。家庭Schema保持原状，
场景/经历/图谱联合扩展在 personalization.schema.json，契约0.11-draft1；跨层仅影响Python服务、SQLite JSON、Web与示例工具。
我的场景和示例家庭是两个来源，示例不写入用户记忆，旧5003经历不回填或替换。

开发页主入口为“播放真实开发演示”，按需求摘要→实际工具操作→真实新增代码→独立验收→接入家庭五步展示。
读取已有 jobs/activity，只回放保存事件；不生成假的模型思考，不调用新模型。摘要解释任务要求，工具列表来自实际会话，
源码/字节摘要及12项验收来自同一已验收候选。接入为虚拟能力登记，与网站发布不同；未接入时不显示已完成，
接入后“试试”仅填入新需求，仍单独授权。重新开发与连接状态、历史来源证据收进折叠区；重新开发仍显式确认额度消耗。
切换住户立即清空代码、来源和任务；只展示当前身份的开发记录。失败或无真实记录不补写工具事件或成功结论。

2026-10-28只读复核ECS同一真实亮度候选已ACTIVATED，有原activation事件；这是现行事实，不归因给本轮发布或新模型调用。
本机验收读取并复制该原始回执/源码和API活动到隔离库，作为真实ECS记录回放；未向云端写入。
CLI运行期edit/write模式漂移限制仍保留，不宣称OS强隔离。下方“待接入”为2026-10-27发布瞬间的历史记录。

## Linux现场验证补充（2026-10-27）

本轮ECS原生26.8.8已完成一次真实亮度候选生成，运行/导出退出0、源码归因与清单核验、12项纯行为通过，
候选待接入；不等于原严格只读Launcher已迁移Linux。CLI结束后edit/write模式被改为*，输入权限摘要仍可绑定回执，
当前运行期权限文件与输入不同；审计保留该差异，只证明本次实际工具事件与生成文件符合范围，不宣称OS强隔离。

## 0.10：口语控制与开发环境预检（2026-10-27）

家庭控制扩大完整祈使句的口语表达，支持设备名前后动作、请/帮我/小星、开一下/关上等；
否定、引语、假设、将来约定与讨论性疑问不能被该路径转成动作。设备范围、参数、版本、约定和独立授权门不变。
设备面板任务标 DEVICE_PANEL，实际对话标 USER_MESSAGE；虚拟执行域本身不证明输入来自脚本模拟。

GET /api/v1/development/readiness 在认证后返回 state、can_start、authentication=NOT_TESTED、checks、detail。
分别检查专用配置、运行程序与精确26.8.8版本，区分 AUTH_REQUIRED、RUNTIME_MISSING、VERSION_MISMATCH、
CONFIG_INVALID、CHECK_FAILED 与 READY。READY只表示可开始，不是实时认证或开发成功证据；接口不启动任务或模型。
检查结果缓存60秒；响应不含密钥、原始错误、安装路径或账户信息。Schema为virtual-home.schema.json的development_readiness。
界面在环境未就绪时禁用开发按钮，明确展示缺项；实际开始仍单独确认额度消耗，候选接入与动作授权继续分开。

Linux产品适配采用官方原生程序和项目独立缓存、HOME/TMPDIR，最小子进程环境只携带三项码道专用配置，
不透传MaaS、其他服务凭据或关闭TLS校验的环境变量。此处不是原严格READ_ONLY_AUDIT Launcher的迁移或放宽。
当前只有本机Windows旧真实亮度闭环成立；Linux运行、实时认证、沙盒行为与云开发闭环必须各自验证，不能由版本预检替代。

个性化应用当前契约为0.10-draft1。下方0.9及既有真实开发记录作为历史阶段保留。

## 当前30设备与独立Web页面（2026-10-27）

当前active目录为30台，仍覆盖10空间；household.devices在Schema中maxItems=30。
支持的类型库可大于当前启用类别，不代表每种类型都存在设备。数据库中旧状态保留，视图仅从当前目录投影；
启动时受控虚拟身份范围同步为当前目录，旧的未完成停用设备计划不能执行。
GET /insights 与 /insights.html 是同一公开Web壳的记忆/开发页面路由，身份、Host/Origin及API授权边界不变。
页面切换和图上交互只影响展示；来源查看器不修改记忆，修改仍走原有确认和版本流程。

## 2026-10-27 Web与ECS虚拟交付增量

后端仍只监听127.0.0.1。新增显式 --public-origin，仅虚拟模式且为无路径/凭据的HTTPS origin，
供当前轮授权的反向代理使用；默认Host/Origin限制不变，不信任任意Forwarded/Origin。
客户端资源/API以页面子路径解析，与其他作品隔离；本轮ECS为local_rules，演示数据独立，
未部署MaaS或码道凭据。10空间/77设备俯视消费原spaces/devices，不增加命令/状态字段。
查看、放大、重绘不执行动作；详情和场景仍先计划、独立授权，再按回读改图。
1000组是实际运行的软件模拟，不能解释为实体行为、模型训练或真实住户确认。
设备类别/完整场景句是受限识别；否定、问题、假设、引语不直接生成家电动作。

唯一产品入口继续为 `tools/finals_semantic_bridge.py --personalized`，增加显式 `--virtual-home`。
这是产品软件执行域，不是新的物理设备 Manifest、IoTDA 产品或正式 Gateway，也不提升 E2–E5。
个性化应用契约增量为 `0.9-draft1`；已有场景决策、确认、关系和 Product Agent 四接口保持兼容。

## 模式与数据

默认预览仍不执行设备；`--execute` 仍只连接正式 Product Agent。`--virtual-home` 与正式执行/身份文件互斥，
只绑定本机环回地址，使用单独 `virtual-home.sqlite` 和虚拟身份文件。三个住户和四个房间是显式模拟配置，
不预置其私人习惯、经验或共享约定。所有虚拟快照与动作回执包含 `source=SIMULATED`。

虚拟适配器复用灯光快照的读取形状供既有新鲜度检查使用，但必须保留 SIMULATED 来源，不能当作真实 Gateway。
原 Device Contract 不扩展。状态模型、设备范围与开发请求 Schema 见 `virtual-home.schema.json`。

## HTTP

接口均沿用当前 Host/Origin、Bearer 身份、限流和请求大小限制。

| 接口 | 语义 |
|---|---|
| GET `/api/v1/home` | 当前身份有权查看的虚拟房间、设备状态、活动扩展；只在虚拟模式存在 |
| POST `/api/v1/requests` | 原场景对话仍走既有智能体；受限的直接灯控/精确百分比亮度需求走虚拟任务；仍不直接执行 |
| POST `/api/v1/authorizations` | 根据任务种类分派原记忆/场景确认或虚拟动作授权，校验身份、过期、约定及能力版本 |
| GET `/api/v1/tasks?request_id=…` | 同一 owner 的持久任务恢复；执行中断保持 UNKNOWN、不自动重放 |
| GET `/api/v1/development/jobs` | 当前 owner 最近开发任务及公开阶段摘要，不返回原始 JSONL、凭据或机器路径 |
| POST `/api/v1/development/jobs` | `{request_id, capability:"brightness", approved:true}`；单写者、幂等启动 |
| POST `/api/v1/development/jobs/{id}/revalidation` | `{approved:true}`；仅owner的清单门或精确export绑定门失败任务，绑定原始请求/会话/源码，保留原失败，不调用模型 |
| POST `/api/v1/development/jobs/{id}/activation` | `{approved:true}`；只接入已独立验收且哈希未变化的候选，不执行旧需求 |

任务新增 `kind=virtual_action|capability_gap`、`execution_mode=virtual_home`、`source=SIMULATED`；
前者使用原标准 PENDING_AUTHORIZATION/SUCCESS/DENIED/UNKNOWN 状态，成功结果为 VerifiedVirtualState。
能力缺口仅为 NEEDS_INPUT/CapabilityMissing。场景任务仍可产生真实软件经历；直接灯控不伪造“已确认的场景”。
条件范围仍只有 other_resting。直接虚拟动作复核双方已确认且设备范围匹配的共同约定，不借新入口绕过关系约束。

状态变更和子命令回执在同一 SQLite 事务写入。重复动作 ID 不再次修改状态，冲突内容拒绝。
授权前未发生状态变更。每个步骤获得新鲜虚拟状态并核对目标；异常不自动重试或假定回滚。
亮度设置只改亮度，保留开关和模式，避免把“调亮度”扩大为“开灯”。

## 码道开发边界

现有 `engineering/tools/codearts-env-launcher.ps1` 与严格只读 Runner 不变。
新产品开发由 `tools/personalization/development.py` 在独立 ignored `.local/virtual-development/{id}/source` 中调用。
本版只支持一个明确的首次目标：虚拟灯光亮度调节；不是任意应用代码的通用自动开发。

只接受专用进程环境或 ignored `.local/secrets/codearts.env` 三键配置，文件配置核验 Git ignore、路径和当前用户独占 ACL。
子进程只得到最小运行环境与码道专用三键，不继承 MaaS、IoTDA、Wi-Fi 等其他凭据。
`demo/configure_codearts.ps1` 以隐藏输入调用既有安全初始化流程，配置后可重新点击开发入口，无需从日志找回密钥。

每次使用唯一任务/nonce，核验真实CLI版本26.8.8、会话、完成工具、终态、导出和文件范围；源码必须逐字节匹配最后一次真实completed write。
使用官方原生exe、独立运行缓存、sandbox和pure模式；按本任务唯一路径允许edit/write，仅允许只读ls，不使用--auto。
Git清单与实际文件（包括ignored）共同核验；三份已核验CLI启动元数据仅按精确路径+SHA单列，未知文件或内容变化拒绝。
候选仅为 `capability.py` 中的 `apply(state,value)`，无 import/执行/网络/任意语句。
独立 AST 检查与 12 个灯光状态组合验收通过后，才进入 READY_FOR_ACTIVATION。
宿主通过受限表达式语义解释候选，不 import 或 exec 生成代码；不允许其读文件或执行系统命令。

用户再确认接入，复核源码哈希与回执，登记后新请求单独授权使用。源码变化会停止动作。
失败、认证缺失和服务中断不激活能力，保存上一可用家庭状态和真实现场。
仅凭提示词或事后检查不构成操作系统级隔离。2026-10-27已完成一次真实带认证亮度写入/验收/接入/授权回读；测试fixture仍不计入真实调用证据。
重验先保存不可变initial-verdict，再核对原始JSONL、请求nonce、会话导出、真实写入字节、清单和12组合。未知/其他失败不可重验。
重验任务的退出码证据明确来自原worker已通过运行和导出退出检查后到达清单门；不把推导伪装成独立历史进程文件。

## 页面与证据

左侧平面图显示真实虚拟状态；右上可切换当前住户的记忆关系和开发阶段；右下对话沿用确认、反馈和纠正流程。
更换住户立即清空旧图谱和开发列表，后端继续按 owner 过滤。图谱统计只来自实际记录，不填充节点数量。
轮询只读取状态；重绘、重放事件和查看图谱不会触发动作。记忆编辑、关系确认和设备控制仍各走各的后端入口。

软件回归涵盖原有智能体、虚拟场景闭环、直接灯控、持久化、幂等、隔离、共同约定、离线、候选安全及实际 HTTP。
真实生成/验收/激活证据来自带认证会话，任务和源SHA见HANDOVER；本机软件成功不代表云端上线、HarmonyOS 6接入或实体闭环。

2026-10-27：专用配置/只读查询和一次真实有界虚拟亮度开发均已验证；不提升为通用开发能力。
本机独立码道缓存通过官方原生可执行文件访问，所用环境字段来自已安装官方启动器；不继承全局项目配置或其他服务密钥。

### 产品码道 Token Plan 路由

自开发可由仓库外专用配置显式选择 maas-plan/deepseek-v4.1-flash 和官方 https://api.modelarts-maas.com/plan/v2。
未配置继续原内置模型；存在但无效必须阻止开发，不自动回退其他计费线路。每任务独立复制最小provider配置、0600保存，
不把MaaS凭据传给独立验证器或原READ_ONLY_AUDIT。预检model/billing_route为配置事实，authentication仍NOT_TESTED；
实际计费需服务端成功调用与账单，不因baseURL或models列表就宣称额度已扣。新任务回执记录实际模型，旧会话模型保持历史值。
