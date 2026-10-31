# 当前状态

## 2026-10-31 整体视觉新版已发布（当前）

用户本轮明确授权后，参考ECS Personal Archive主站的浅色纸面、蓝色强调、玻璃卡片与编辑式字体，
统一家庭/记忆/开发及主要弹窗。日光户型保留暖黄灯光、蓝色运行状态；对话蓝底白字、图谱浅底分类色、
开发局部深色终端与浅色源码/验证区配套，原动画/暂停/倍速/全屏/授权流程保持。
17项JS回归、48工程、11本机UI及32公网只读检查通过；1024平板/390窄屏无横向溢出，
公网浏览器已实际显示新版家庭，截图public-home.jpg保存在ignored本轮目录。本机截图明确为隔离夹具。
备份数据库与旧版本后切换43项应用文件，逐表内容指纹一致：5003经历、6039任务、5开发记录、
1已接入亮度能力和30启用设备保留；示例、Plan配置文件内容/所有者/权限以及service/dropin/Nginx均不变。
本轮0模型调用、0能力接入、0设备动作；后端和API契约未变，不提升历史物理证据。
验收、发布与回滚入口见ignored .local/visual-refresh-20261031/ 的publish-receipt.json、public-verification.json、
ui-verification.json、engineering-published.log及final-worktree.json。回滚恢复版本链接，保留后续数据库数据。
下方待发布段落为本机开发时点历史。


## 2026-10-31 参照ECS主站的整体视觉改版（历史：发布前本机验收）

只读参考ECS Personal Archive主页/作品页的实际CSS和页面：浅色纸面、蓝色强调、透明玻璃卡片、
圆角胶囊按钮与编辑式字体。家庭、记忆、开发、设备详情、计划确认和记忆管理统一外观；
日光户型图保留暖黄亮灯、蓝色运行设备；蓝底白字用户消息与清晰计划卡，图谱采用适合浅底的分类颜色。
开发终端保持局部深色，源码/验证为浅色；五阶段动画、暂停/倍速和真实/夹具标识保留。
修正玻璃容器造成fixed全屏工作台相对父容器定位的问题，展开仍覆盖视口；减少动态效果设置保留。
仅cockpit.css及network.js分类色值改变，API、Schema、权限和模型/设备执行路径不变。
17项JS交互/检索/动画回归通过；本机检查家庭30设备、消息/计划、设备详情、18场景图谱路径、
记忆管理、开发暂停/全屏，1024平板和390窄屏无横向溢出；截图为本机隔离夹具，不冒充公网或新模型调用。
当前未发布/未发模型请求，Plan配置和旧线上数据不动；43文件包和截图见ignored本轮目录。


## 2026-10-31 Plan真实码道连通性已验证

按用户“能跑通了吗”执行一次最小真实CodeArts会话，使用现行产品Plan配置与服务用户，所有工具拒绝。
maas-plan/deepseek-v4.1-flash 经 https://api.modelarts-maas.com/plan/v2 返回本轮随机确认原文，
8.79秒、CLI退出0、正常stop、0工具调用；未自动重跑，没有新业务开发记录、能力接入或家电动作。
这是新线路最小连通性/认证响应证据；未用Plan重跑完整代码生成→验收→接入，不代表账单已核验。
预检authentication=NOT_TESTED仍只表示预检本身不发请求，不抹去本次有时间绑定的真实结果。
原始输出保留服务器受限probe目录，脱敏结果见ignored .local/plan-smoke-20261031/result.json。


## 2026-10-31 自开发MaaS Token Plan配置已发布（当前）

按用户本轮指定baseURL及提供的专用密钥，自开发线路配置为https://api.modelarts-maas.com/plan/v2、
maas-plan/deepseek-v4.1-flash。已安装码道26.8.8通过models命令识别自定义模型，此检查不发送推理请求。
每次开发在独立runtime内复制0600最小provider配置；无效配置停止，不回退其他计费线路。
预检新增model/billing_route，实际任务与工作台记录选用模型；旧会话保留原值。普通对话和只读审计不改。
71项相关回归、路径修正后21项复核、48工程及32公网只读检查通过；线上readiness也通过新Schema验证。数据库逐表内容指纹一致，原经历/任务/5开发记录/亮度能力/示例和动画保留。完整discover中断，未宣称全量通过。
未验证密钥实时认证、模型可用性或账单扣减；未运行新模型/激活能力/操作设备。
配置、备份与脱敏回执只在ignored本轮目录或服务器受限目录，不记录密钥。


## 2026-10-31 自开发动画版已发布（当前）

本轮明确授权后发布ECS：五阶段依次点亮/流光、公开输出滑入、保存源码分行展开、原验证结果分批显示；
支持暂停、继续、慢速讲解和2倍速。回放时收起输入区扩大终端，源码阶段自动选择生成文件；
演示按钮默认选择已有验收通过的真实会话，失败记录仍可手动选择，缺失数据不补造。
回放不触发模型调用，源码/验证展开节奏明确属于展示时间；实时阶段仍由服务器记录驱动。
17项JS回归、48项工程及31项公网只读检查通过；公网浏览器实际启动真实记录动画，截图留本轮证据。此前458后端回归本轮未重跑，API/权限不变。
备份并切换应用版本后数据库各表内容指纹一致：5003经历、6039任务、5开发记录、1已接入能力保留；
30启用设备、独立18场景示例、专用配置及service/dropin/Nginx保留。本轮0新模型、0接入、0设备动作。
公网验收与备份/回滚定位见ignored .local/development-animation-20261031/ 内publish-receipt.json及public-verification.json；
本机动画截图为软件夹具验收，不作为真实新码道调用或物理证据。下方待授权段落为开发时点历史。


## 2026-10-31 自开发过程动画（本机完成，待本轮ECS授权）

开发工作台新增五阶段动画：需求进入、码道公开开发记录、文件源码、宿主独立验证、原会话结果。
活动节点发光与数据流、终端新记录滑入、历史源码按行展开、实际测试结果分批展示；支持暂停/继续、
慢速讲解和2倍速，播放后恢复原始完整报告。无会话选择时演示按钮读取已有终态历史，不新增模型调用。
源码与测试展开仅是展示节奏，不声称为原会话生成/验证时间。回放期间隐藏接入按钮，不提前显示最终报告；
失败仍保留失败，缺失报告不补造测试。实时阶段由服务器已有记录决定，计时动画不能制造成功。
软件夹具与真实码道记录明确区分，清空/换会话/换住户取消旧动画，支持prefers-reduced-motion。
本轮仅前端与回归测试/说明变更；设备/Agent API契约、Schema和权限不变，不代表原生CLI TUI或模型内部思维。
17项JS交互/检索/动画回归通过；本机浏览器验证阶段播放、暂停、未提前显示报告，详细证据留ignored本轮目录。
此前458后端回归未在本轮重跑；无云写、无新模型调用、无能力接入/设备动作。旧线上与物理证据保持。


## 2026-10-29 交互修正已发布（当前）

本轮明确授权后已发布ECS：开发页默认空白、清空当前展示但保留服务器历史和运行任务；确认开发后立即展开、
显示提交内容、直接读取新会话，宿主启动记录进入终端；新增明确区分实时与历史的公开记录逐条回放。
记忆页新增当前授权图谱上的只读字面检索与已存关联逐步点亮，显式选择模拟住户；命中/并列/未命中有来源说明。
这是实际图谱查询顺序，不是模型内部思维或神经权重；有限字面匹配不等于一般语义理解，不执行设备。

12项可复现JS交互/检索回归、48工程、31公网只读通过；本机浏览器确认睡前查询10节点9边、默认空白、
历史选择/回放/清空保留、清除路径及未命中。源码未修改后端，本轮未重跑此前458后端测试。
发布备份后逐表内容指纹不变，保留5003经历、6039任务、4开发记录、1已接入亮度能力、30启用设备和独立18场景示例；
本轮0模型调用、0家电动作，service/dropin/Nginx和专用凭据不变。原调度候选仍待接入，不提升物理证据。
证据及备份定位见ignored .local/interaction-trace-20261029/ 的publish-receipt.json、public-verification.json、
engineering.log、acceptance.json、memory-trace.jpg及final-worktree.json。下方待发布段落为开发时点历史。


## 2026-10-29 开发展示清空与指令检索路径（历史：发布前本机验收）

开发工作台默认不选历史已完成记录；可清空当前展示但不删除服务器任务或终止进程，历史可重新选择。
确认开发后立即展开工作台、显示用户已提交需求，并直接读取新任务现场，不依赖全页刷新；
宿主启动/阶段记录进入终端，CHECKING/RUNNING均继续轮询。新增真实公开记录逐条回放，不调用模型；
回放与实时状态明确区分，源码及验收区仍为该会话最终结果，不把回放当重新开发。

记忆页新增只读指令检索：对当前授权图谱的已启用场景名称/触发词/已存表达做确定性字面匹配，
以最长命中排序、最多3个并列结果；示例来源显式选择虚构住户。沿实际保存边关联查询表达、规律、
最多3条经历和目标/约束，从住户起点逐步点亮并显示步骤，命中节点不被40节点概览遗漏。
未命中不补造路径；并列要求选择；不执行设备、不保存习惯、不代表模型内部思考、神经权重或通用语义检索。
切换数据/住户、清除或新指令会取消旧动画，支持减少动态效果设置。API/设备契约和权限未变。

12项可复现JS状态/检索测试通过（demo/tests/test_memory_trace.cjs）；实际安装示例的来源边检查另通过。
浏览器已确认睡前查询10节点9边、默认空工作台、历史选择/回放/清空后保留记录。
此前458项后端回归不在本轮重跑；本轮不修改后端、不调用模型、不写ECS；工程检查结果见本轮ignored证据。


## 2026-10-28 沙盒工作台已发布，真实家庭调度候选验收通过（当前）

用户本轮明确批准发布及一次真实码道开发。工作台已部署到ECS：需求、真实CLI公开回复/工具、
工作区文件、候选源码与独立编译/逐项验证同屏；支持实时追加、文件切换、会话历史和展开查看。
主示例协调洗衣机、洗碗机、热水器的功率上限、安静时段、优先级与电价；仍限两类固定能力。

本轮只运行1次真实CodeArts会话，CLI 26.8.8、模型huaweicloud-maas/GLM-5.2；
任务ecs-energy-20261028-df2834f3cd144c59，会话ses_e7d3a67ddffeNH7cHab1wnY7t6。
生成policy.py共2136字节，SHA256为3db1182a7acf3541d668ba8a4db1cc99a76d42b18cecab67d5a1b23294714680。
实际CLI/export退出均0。首次失败是CLI给包含双引号的完整提示词加了转义包装及固定语言后缀，
严格请求绑定未识别；修正仅接受精确已知包装，不做模糊匹配。保留首次失败，对同一份未修改源码复验，
没有重跑模型。源码归因到该会话最后一次真实completed write，独立宿主子进程完成py_compile、
受限AST契约、40项冻结验收（8语义+32固定种子）及1项三家电联演，均通过。
当前READY_FOR_ACTIVATION，未接入调度能力、未执行家电；原亮度能力仍已接入。

458项软件回归、48项工程检查、15项本机浏览器检查及31项公网只读检查通过。
本机复杂会话夹具明确标识SOFTWARE_FIXTURE；公网新调度会话为CODEARTS_LIVE，二者不混用。
发布前备份数据库/旧版本，切换时逐表内容指纹保持一致；保留5003历史经历、18场景独立示例、
30台启用设备、原亮度能力与专用配置。基础service/dropin/Nginx不变，未读取或修改凭据。

这里展示实际headless CLI公开输出及工具记录，不是原生TUI、任意服务器终端或多轮CLI续聊；
不展示或编造内部思维链，不宣称操作系统级强隔离。验证不导入执行生成Python，使用有界解释器。
日常对话仍local_rules，MaaS未配置；HarmonyOS6原生端及物理E0–E5不提升。

验收与回滚入口在ignored .local/sandbox-workbench-20261028/：publish-receipt.json、
public-verification.json、live-accepted.json、regression-publish-final.log及engineering-published.log。
原始输出/凭据保持仓库外或ignored；回滚仅恢复发布链接，保留后续数据和失败记录，不用旧库覆盖。
下文“本机待发布”为当时历史记录，不能覆盖本节新实测状态。

## 2026-10-28 沙盒开发工作台（历史：发布授权前本机验收）

用户要求把码道开发现场摊开看，已将亮度五步回放替换为CLI式工作台：受限需求输入、会话选择、
真实公开text/工具输出、只读工作区文件、源码摘要、独立编译/逐项输入输出和失败记录同屏，支持展开、跟随输出与历史查看。
主示例改为已有家庭用电/安静时段协同调度，固定契约支持功率、优先级、连续时段、低价与噪声约束；
用户brief真实进入任务但不放宽工具/路径/验收范围。仍是两类有界能力，不是通用任意项目编程或多轮CLI续聊。

新增GET workbench按owner授权，最多200项/8MB事件，文本脱敏、去ANSI、只呈现公开输出（不读取reasoning），
拒绝任务/候选路径symlink，固定三类文件可看，截断不当作完整验收。候选可在验收前查看，报告按源码SHA绑定。
新增宿主development_verify真实子进程：py_compile生成字节码但不执行候选，行为在既有受限AST解释器检查，
逐项输入/输出/断言及失败保存；模型退出、源码归因、编译、行为、接入与动作授权各自独立。
CodeArts环境与独立验证环境分离；既有READ_ONLY_AUDIT Launcher不变，权限模式漂移不视为OS强隔离。

当前代码实测调度冻结用例是40（8语义+32固定种子），新增三家电展示用例1项；旧文档“41冻结用例”属计数漂移。
本机456项软件回归、48项工程检查通过，15项浏览器检查通过（实时追加、成功/失败、文件切换、展开报告、刷新保留、住户隔离、旧真实记录边界）。
完整产品_run测试只mock厂商进程/导出与清单，实际运行宿主验证子进程，故不作为真实新码道开发证据。
复杂调度UI使用明确标识SOFTWARE_FIXTURE，编译/测试实际本机运行；不能冒充码道生成或已接入调度器。
只读取回原线上亮度任务request/events/source，实际公开回复和2工具的新投影通过；旧12项验收不补造编译日志。

本轮未调用新模型、未发布或改云端/线上数据库；既有ECS0.11/30设备/5003历史经历与亮度能力保持原发布状态。
上线须先备份数据库/旧版本，再发布应用并重启；一次真实调度开发会消耗码道额度，失败保留、不自动重跑、不自动激活或执行家电。
仓库根AGENTS第12条要求每轮云写单独授权，旧轮批准不复用。工程检查/发布包摘要见ignored本轮验收，物理证据不提升。



## 2026-10-28 新习惯、丰富记忆与真实码道回放已发布（此前批次）

用户本轮明确授权后，40项应用资产及独立18场景示例已同步ECS，先备份数据库和旧示例，再切换并重启。
原5003经历、3场景、6035任务、77条历史设备状态、2开发记录和1项已接入能力在发布前后计数一致；
场景/经历/反馈/规律/关系/约定/设备状态/开发记录/已接入能力的内容指纹也一致。当前启用设备仍30，
基础服务/dropin/Nginx不改，码道配置未读取或修改，原亮度能力接入状态保留；无新模型调用、未向线上发送设备动作。

本机443软件回归、48工程、22界面验收通过；新1000组/1009经历的来源、Schema、完整性与规律来源复核通过。
Linux发布前在隔离临时库通过原句新习惯→确认→调用→独立授权→三设备回读；公网24项只读检查通过，
全部Web资产逐字节匹配，示例18场景/1091节点、原码道活动/已接入状态和预检READY成立，旧作品200、私有API仍403。
公网浏览器实际显示18场景筛选及各类计数，截图留在ignored证据；本轮公网未重跑完整点击级回归，不能混称22项为公网结果。

演示数据：3虚构住户18场景，9规律、6关系、12约定、22目标、12约束、9表达；成功829、取消82、待补充89。
原5003条属于历史批次，与新示例分开；不回填成用户记忆。示例日期虚构、实际采集时间和原话分别展示。
真实开发演示回放已保存码道会话，展示需求摘要、真实工具/代码/12项验收和接入状态，不伪造思考或重跑模型。

限制：线上仍为local_rules、MaaS未配置；条件领域仍是other_resting，有限词法不是通用理解，HarmonyOS6客户端仍待验证。
CLI运行期权限模式漂移边界沿用此前记录，不宣称OS强隔离；历史物理E0–E5和active_task不变。下方“待发布”为当时本机验收记录。

## 2026-10-28 多设备新习惯、丰富记忆与码道回放（本机，待发布）

已修正用户消息的文字/背景冲突；明确“每次回家...”直接创建新的多设备习惯草案，支持灯、空调26℃、音响音乐模式。
确认保存不执行设备，调用后再独立授权并逐项回读；更改/停用/删除、同请求冲突、参数/住户范围和共同约定均重新核对。
有限规则及other_resting条件范围保持明确，不声称通用理解已完成。

新独立示例为3个虚构住户、18个生活场景，1000组检查通过，1009经历、152反馈、9规律、6关系、12约定、
22目标、12约束、9表达；1000条经历投影保留规律来源。默认40个分类均衡节点，来源筛选、计数、重排和详情时间原话可查。
模拟虚构日期与实际采集日期分开；不写入真实住户库，不替换旧5003经历，不代表模型训练或一般准确率。

开发页改为五步真实记录回放：需求、工具、代码、独立12项验收、接入家庭。已有回放不消耗新模型额度；
另开真实开发仍需确认。只读复核线上原亮度候选已接入（原activation事件），此前“待接入”是历史发布瞬间状态。
本轮443软件回归、48工程检查、22项浏览器验收通过；契约0.11-draft1。未调用新模型、未写云端，当前新版仅本机。
原30设备/10空间、MaaS未配置和HarmonyOS6客户端待实测限制不变；不提升硬件E0–E5或改变active_task。

## 2026-10-27 新版已发布，ECS码道真实开发验证完成（最新）

用户本轮明确授权发布、安装码道运行环境与专用配置，并执行一次真实亮度能力开发验证。
口语控制/意图区分、带原话与时间的经历查看器、六场景54条只读模拟示例已同步ECS。
发布前备份并保留现有数据库；发布瞬间场景3、经历5003、任务6022、历史设备行77均未改变，
当前active设备仍30。基础服务单元和Nginx不改，仅增加码道专用EnvironmentFile引用；密钥不进入代码/输出。
公网22项功能检查与11项浏览器检查通过，源资产逐字节匹配已验收版本，旧作品200/私有overview403。

CodeArts CLI 26.8.8 Linux原生程序已安装；实际会话生成122字节capability.py，独立12组合通过。
会话ses_e82240016ffehV3xw5NTzs5GgA；任务ecs-brightness-20261027-828aab42be74d579；
源码SHA-256 1af03de0acb3aec1768a6ceed6cd146fd46e83a8443a071149803420136c3026。
运行/导出退出0，实际工具事件、最后真实write字节、候选清单、导出会话和纯行为已再次核对；
仅发起一个新开发会话，没有模型重跑。候选状态READY_FOR_ACTIVATION，未激活、未执行灯光动作；页面可确认接入。

额外审计边界：CLI将输入的edit/write文件模式重写为*，其余列出的拒绝项保留；输入权限摘要与回执匹配，
但运行后文件摘要/语义不同。保留独立检查初次失败和漂移诊断，不宣称运行期权限文件未变或OS强隔离。
本次实际工具行为/文件字节/AST与12项行为验收成立；原严格READ_ONLY_AUDIT Launcher不因此获得Linux验证。
此运行期观察先留在ignored证据与当前状态，不以原始日志创建工程记忆或推断未证实根因。

本机432回归、48工程、19界面通过；本轮调用一次码道开发会话，具体底层模型请求数与额度以服务账单为准。
云端日常对话仍local_rules；未配置MaaS，通用理解和HarmonyOS6客户端仍待完善。历史硬件E0–E5与active_task不变。

## 2026-10-27 对话意图、经历来源与开发预检（发布前本机验收记录）

扩大完整口语控制句；长期保存须有明确意图和目标，闲聊与无目标的“今天/以后”不建习惯。
已知“休息”场景调用与他人休息条件分开。当前仍为有限规则，云端MaaS尚未配置。
经历记录实际输入与采集时间，展示来源、日期、原话、设备和结果；旧记录缺原话时如实说明，
不回填历史。删除场景/经历/关联同步清除相关原话副本。
新增隔离只读的阅读、专注、观影、睡前、起床、休息六场景示例：54经历/60任务经授权与回读；
虚构10月1–4日情境与真实采集时间分开，旧1000组不改写，不作为用户历史或模型训练。
码道预检分别显示专用配置、运行程序和版本；READY仅表示可开始，实时认证仍NOT_TESTED。
本机专用配置与26.8.8程序通过预检；ECS只读确认缺少运行程序和专用配置。
官方Linux固定版包已在忽略目录备妥，Linux真实开发未运行；未调用模型、未改云端。
当前契约0.10-draft1；432项软件回归、48项工程检查、19项本机界面检查通过；发布待本轮授权。历史active_task、物理证据与严格只读Runner不变。

## 2026-10-27 首页布局、独立记忆页与30设备（最新）

已按用户反馈把首页改为大幅全屋俯视图与右侧纯对话，压缩标题/统计，户型随可用宽高调整；
家电图标不随房间横向拉伸。当前启用30台虚拟设备、10个空间，原77条设备状态仍保存在数据库中，
停用设备不出现在视图和授权范围；其未完成计划返回DeviceRetired并停止，历史任务/经历不删除。

记忆检索与能力开发迁至 [独立页面](https://113.44.171.23/space-agent/insights)，支持直接访问/刷新、
页内导航和浏览器返回。网络默认最多30节点，可显式选择100或最多1000；图中记录与总数分开，
不添加装饰节点。颜色区分住户、场景、经历、规律、关系和目标，支持点击来源/关联、滚轮与按钮缩放、
拖动画布、拖动节点、类型筛选、搜索、复位、键盘选择和专注视图；只改变展示，不修改记忆或权限。

性能：家庭页不绘制或轮询完整图谱，进入记忆页才拉取；开发任务仅在开发页读取。
相同状态不重建户型SVG，相同图数据不重建网络节点，缩放/拖动位置在普通刷新后保留。
416项软件回归和本机/公网浏览器交互验证通过；桌面户型实际占用左侧约93%以上宽度。
默认约30个节点的交互表现不代表显式展示1000个节点时也无成本。

用户本轮单独确认同步ECS后已发布，代码版本切换前备份数据库，保留上一发布版本；
服务配置/Nginx未改，线上数据库未替换，原5003条模拟经历保留。1000组数据来自此前77设备的模拟环境，
不是把历史数据改写成30设备重新采集。MaaS、码道云环境和HarmonyOS6限制与上一阶段相同。
本轮未调用模型、未重采1000组，也未改变历史硬件任务或证据等级。下方均为此前版本记录。

## 2026-10-27 全屋俯视、模拟采集与 ECS 部署（当前增量）

已改为十空间/77台虚拟设备同图俯视户型：家电SVG、家具/墙体层次、灯光空间照明、运行标记、
点击详情、独立计划授权、放大及响应式布局。点击/对话→计划→授权→执行→回读→图上状态已在公网验证。
修复输入提交旧值、清单刷新改变目标、超过100条展示上限使计划自失效；补设备类别口语、场景完整句、
否定/引语边界。来源和权限变化仍须重验，UNKNOWN不重放。

同一隔离模拟家庭首次1000组997通过，保留3次STALE_POLICY失败；修复后新库1000/1000，
5003经历、6006任务、7000动作回执。36个有/无记忆成对预留场景通过，未授权执行0。
数据为local_rules运行与脚本模拟反馈，不是模型训练或真实用户习惯，不宣称通用准确率。
列表/图谱展示最近100/最多1000经历，owner全部累计数另计，模拟来源可追溯。

已部署至 [星居AI](https://113.44.171.23/space-agent/)，独立服务和数据，仅接管此子路径；
旧作品正常，私有overview仍403。最终软件412、本机/公网UI各18及公网专项12项通过；工程48项通过。
当前23 ACTIVE / 5 CANDIDATE。云实例仍是受限规则，MaaS与码道环境未迁移，未调用模型；
HarmonyOS 6、用电调度候选、一般多人推理未完成；不提升硬件证据或改历史任务。
完整交付、限制和原始证据位置见交接文档顶部。下方为历史阶段。

## 2026-10-27 恢复：补完验收，再补齐全屋设备视图与密集网络视觉（未调用模型）

用户恢复后先补完已写入代码的验收，再补齐此前面向用户承诺但尚未实现的全屋设备视图与密集记忆
网络视觉；全程未调用码道或 DeepSeek MaaS。
基线 HEAD `51aacec`（分支 `codex/personalized-space-agent`），展开后的未提交改动按原样保留，
证据与原始日志只写入 ignored `.local/resume-verification-20261027/`。

- 修复一处**已写代码的回归**：`tools/personalization/development.py` 把候选源码读取从
  `read_text` 改成 `read_bytes().decode()` 后，Windows 上 `Path.write_text` 的 `\n`→`\r\n`
  翻译使测试夹具字节与真实 completed write 不一致，4 项 `AppError` 因此失败。
  [虚拟家庭契约](contracts/virtual-home-service-contract.md)第 50 行要求"源码必须逐字节匹配
  最后一次真实 completed write"，真实现场（`codearts-live-20261027-r2-5fa7a19a`：153 字节、
  LF-only、sha `cec37095…`，与 receipt 一致）证明字节校验正确，故修正的是夹具写入方式，
  未改任何断言，并让 `apply` 与 `activate` 统一按同一份字节校验。
- 补齐 **Schema 传播缺口**：`GET /api/v1/home` 已返回 `spaces`/`devices`，而
  [virtual-home.schema.json](contracts/virtual-home.schema.json) 仍只有 `rooms` 且
  `additionalProperties:false`（测试因此报 `Additional properties are not allowed`）。
  已同步 `spaces`/`devices` 形状与 `capability` 枚举；41 个 `kind` 与设备目录逐一相等。
- 当前工作树验收：演示回归 **405/405**（新增 `test_virtual_household.py` 43 项与
  `test_virtual_energy.py` 31 项专门模块测试）、工程校验 **48/48**、本机 HTTP 验收 **38/38**、
  headless 渲染后 DOM 断言 **13/13**（灯光计数随真实授权动作由 0 变 2，回读时间来自服务端）。
- 新增模块测试覆盖了此前零覆盖的扩张代码：10 空间/77 设备目录与字段范围、批量执行与幂等、
  五个场景（含离家不碰冰箱/门锁/报警的反例）、工作流过期/陈旧/冲突/越权边界、
  调度验收器的正向参考实现与 8 类负向控制（非最低价、缩短时长、漏设备、忽略安静时段、
  超功率、改动输入、直接全延期、错误输出结构），以及受限解释器的名称/调用/预算/签名边界。
- 本轮补齐 **全屋设备视图**：平面图之外新增"全屋设备"视图，10 个空间可点选，按空间列出
  77 台真实设备（类型化控件：数值滑杆 / 枚举下拉、额定功率标为**估算**、受保护设备单独标记、
  已知灯光亮度只读并提示走已接入能力），并给出回家/离家/睡眠/影院/清洁五个跨设备场景入口；
  每个动作仍是"先生成计划、再单独授权、后状态回读"。
- 本轮补齐 **密集记忆网络视觉**：`tools/personalization/web/network.js` 提供脑状 / 分层两种观察
  方式、可展开到更大观察面、命中路径点亮并带流动光点；粒子与辅助线由固定种子确定性生成，
  与真实节点/关联计数**分开显示**，不把装饰粒子计为已学习记忆，也不宣称展示模型内部神经权重。
- 真实浏览器点击级验收 **27/27**：CDP 驱动本机 headless Chrome（脚本与日志在
  `.local/resume-verification-20261027/ui-acceptance/`）验证空间/设备计数来自服务端、
  厨房 14 台设备与受保护标记、设备卡生成计划→单独授权→回读"已开启"、空间摘要由 15 台开启
  变为 16 台、两种观察方式与展开、真实节点来源详情；同页 `test_virtual_home_http.py` 增补
  `/network.js` 资产可达断言（防静态白名单漏配导致页面静默降级）。
- 已按 `record-engineering-memory` 流程沉淀一条 ACTIVE 工程记忆
  `personalization.candidate-byte-binding-under-windows-text-mode`（Windows 文本模式换行翻译与
  逐字节候选归因），并同步 `book/project.json` 的 `active_records`；`engineering/tests` 30 项通过
  （11 跳过）。Schema 传播与接口变更本就受仓库规则约束，未再重复记为记忆。
- 解释器事实：演示回归须用 `.local/venv/bin/python.exe`（3.12.7，含 jsonschema/PyYAML）；
  系统 `python`（mingw 3.12.7）缺 jsonschema，会让 10 项 Schema 测试报导入错误而非通过。
- 仍未完成：用电调度预演 FAILED、无候选、未接入；完整可见开发沙盒前端（固定要求、一次真实
  运行的真实 ID 与开始时间、逐用例明细、失败重试入口）未补齐；全屋页面的实机/云端效果不适用
  （本机虚拟家庭，不提升物理或云端证据）。

## 2026-10-27 历史状态：用户暂停功能开发，仅更新交接（已被上文取代）

职责已明确：码道只承担产品“自开发”流程中的受限候选能力开发；其他设备、网页、网络视觉、记忆/协调、宿主与验收模块均由主开发助手完成。完整要求、职责表、暂停现场与恢复注意事项见 [HANDOVER](../HANDOVER.md)。

10空间/77设备与调度器的部分源码已写入，尚未完成完整回归、接口传播、网页或真实能力接入验收。真实预演在用户要求暂停后已停止，未产出候选、未接入。当前不继续编码、不重试模型，等待用户恢复指示。下方331项/48项通过为前一亮度版本的历史结果，不覆盖当前新增工作树。


## 2026-10-27 本机家庭与真实码道闭环（0.9 / E1）

已完成四房间、三位显式虚拟住户的三分区网页：左侧家庭平面图，右上实际记忆/码道开发，右下对话。
场景教学→确认记忆→召回计划→独立授权→虚拟执行→状态回读→经历记录可运行；私有记忆按住户隔离，
双方确认的设备范围共同约定仍会约束新动作。既有记忆管理、反馈和纠正入口保留。

用户确认体验版剩余10500积分后，已进行两次真实码道会话。第一次因非交互CLI的文件写权限拒绝停止；
第二次由 CodeArts CLI 26.8.8 / GLM-5.2 实际写入唯一业务文件 capability.py，源码153字节，
SHA-256 `cec370950b702cee5366828acc92b628d771e9c65571f269c57498e3902658ac`。
会话 `ses_e85434abbffezZKYmFRKfYhcIK`，任务 `codearts-live-20261027-r2-5fa7a19a`。

第二次最初被严格清单检查拒绝：CLI自行创建三份固定启动元数据。监督者修正了验收器，
仅按精确路径和SHA单列CLI 26.8.8固定文件；忽略文件也扫描，额外文件或内容变化仍拒绝。
**未改码道生成源码、未重新调用模型**。原失败回执保留，重验绑定原请求、真实工具写入字节和导出会话，
12个灯光状态组合通过后确认接入。独立亮度请求待授权时状态不变，授权后书房亮度50%→60%，
开关和控制模式保持原样，结果 SUCCESS / VerifiedVirtualState。房间面板只在能力已注册时出现亮度控件。
生成代码由已验证的极小AST表达式解释器消费，不使用 import/exec；只支持这一项受限虚拟亮度能力。

原始事件、导出、首次失败、验收回执和真实HTTP证明保存在 ignored `.local/cockpit-20261027/live-trial/`
及 `.local/virtual-development/` 对应任务目录。CLI退出码证据对重验任务明确记录为“原worker已通过运行/导出退出检查后到达清单门”，
不伪造当时没有单独保存的进程退出文件。监督者修改的是产品适配、权限配置、验收器和界面；生成文件归码道。
这证明一次本机软件闭环，不证明任意程序自主开发、OS级强隔离、云部署、HarmonyOS 6新入口或实体动作。

启动：`pwsh -NoProfile -File ./demo/start_personalized.ps1 -VirtualHome`，本机地址 `http://127.0.0.1:8798/`。
仍默认本地受限理解。码道专用配置入口 `demo/configure_codearts.ps1`，原严格 READ_ONLY_AUDIT Runner不变。
本轮没有购买套餐或开启按需付费；调用会消耗额度，最终积分消耗以控制台为准，模型元数据cost=0不作为账单。

最终回归 **331/331**（虚拟家庭/开发相关48项），工程校验 **48项通过**。实际网页已验收记忆教学、
授权执行、状态回读、账号隔离、开发结果和新能力；横屏输入区与竖屏无横向溢出已检查。
新增工程经验 `codearts.fixed-bootstrap-metadata-is-not-business-output` 为ACTIVE，仅适用本模块CLI 26.8.8候选清单；
证据为可重复的正反例E1测试。当前工程记忆21 ACTIVE / 5 CANDIDATE。

后续优先提高现有记忆/共同约定/条件判断的泛化能力，再运行隔离的持续生活模拟和成长对照；
千条经历、任意多人推断、云部署和平板接入仍待实施。下方旧阶段快照按发生时刻保留，当前事实以本节和第2节为准。


## 2026-10-27 早期设计快照（历史，当前状态见顶部）

已把用户确认的方向写入 [HANDOVER](../HANDOVER.md)：左侧多房间平面图、右上记忆检索/码道能力开发、右下对话；持续模拟形成同一经验网络，增加有/无记忆对照、独立预留集与真实成长回放。先验证一次真实码道虚拟能力扩展，再扩大模拟和展示。详见 [ROADMAP](ROADMAP.md)。这些均为 PLANNED_NOT_IMPLEMENTED，应用仍为 v0.8 / 0.8-draft1，本轮未改代码、接口、Registry、设备或云资源。

此前已上线星居 AI 介绍页，位于作品列表的第三项；当前只含介绍与标注的固定示例，不是在线 Agent 或虚拟家庭。资源可达检查有记录，浏览器视觉验收未完成。云端 Agent、HarmonyOS 6 新入口、1000 量级持续模拟及产品内码道开发闭环均未实现；现行码道公共 Runner 仍只读。283 项软件测试不是模拟经历数。

2026-10-27 已核对北部赛区公开规则，码道核心使用与真实证据、评分和五目录交付要求已记入交接文档；用户报名资格、材料齐备及多赛复用尚未核验。历史硬件任务和 E0–E5 状态保持原状。

本次文档增量的 Engineering Validator 48 项通过，Git 空白检查通过；应用 283 项测试和有限 MaaS 结果仍引用上一开发轮次，未作为本轮新测试结果。

## 2026-10-26 条件范围与当前时态（应用 v0.8 / E1）

- 自己或某个人醒了不能推出无人休息；明确其他人休息不被个人否定抵消。整体冲突、过去状态或缩短原话隐藏反例时澄清，保留UNKNOWN。
- 仍只支持other_resting条件，未添加人物身份。事实提案仍需确认；状态词共用失效检查，醒着/未睡等新状态在理解服务调用前停用旧确认。
- 状态被模型跳过、假设被误作事实时，后端只提出核对问题，不自动补事实或计划。明确本次请求可在核对后继续，假设不排队，动作不继承授权。
- DeepSeek条件开发首次5/6、复验6/6；预留首次5/6（假设被拦住但未形成澄清选项），修复回归6/6；另补新表达首次4/4。原失败保留，小集合不是统计准确率。
- 工程校验48项通过；按用户要求仅后台验收，本轮未进行浏览器操作。
- 完整演示 **283/283**（新增范围测试19）。工程经验新增 `personalization.individual-state-is-not-global-condition`，当前20 ACTIVE / 5 CANDIDATE。
- 契约/Schema/Registry同步0.8-draft1，字段形状兼容。后续按用户要求：后台临时数据库/模拟接口回归，有限模型验证，稳定批次统一更新本机预览；仅界面变化或阶段验收再开网页。
- 当前仍为本机智能体软件，Harmony平板、云部署、虚拟家庭与实体操作均未实施。


## 2026-10-26 当前问题的泛化理解（应用 v0.7 / E1）

- 新增带原话的语义选项候选：口语、省略及中英文表达可映射到当前后端标签；模型不能提供任务ID、事实或授权。
  完整序数短答按当前顺序选择（1–20）；含糊回答明确保留当前问题，不续期，新话题不保留旧选项。
- 选择重新绑定账号/会话/设备、场景版本及有效期。条件仍待核对；长期范围只生成待确认草案，动作仍需独立授权。
  场景名指代不等同于当前休息事实。当前问题中的引语先由后端阻止选择，避免把他人立场当作用户决定。
- 演示 **264/264**（新增24）。DeepSeek开发12/12；预留首次10/12（一处场景指代遗漏、一处未执行的错误候选），
  原失败保留，修复后仅作为回归12/12；另补充的新表达挑战首次10/10，错误候选0。固定软件样本不是统计准确率。
- 契约/Schema/理解层/Registry同步0.7-draft1，旧八字段理解协议兼容。评估入口新增
  `python -m demo.evaluate_personalization_generalization --provider maas --suite challenge --output .local/evaluation/new-report.json`。
- 工程校验48项、未改动的Harmony静态31项通过。浏览器实测引用拒绝与新口语选项承接，长期场景不变，无JS错误；本机预览已更新。
- 工程经验新增 `personalization.quoted-slot-answer-is-not-speaker-consent`，限定当前澄清边界，当前19 ACTIVE / 5 CANDIDATE。
  继续专注智能体；平板入口、云部署、虚拟家庭、真实设备与传输代码均未改动。


## 2026-10-26 智能体经验判断与约束修正（应用 v0.6 / E1）

- 当前工作仍为智能体核心。后续目标改为华为 HarmonyOS 6 平板与云端虚拟家庭；不继续本轮的
  OpenHarmony 平板接线，不做云部署或实体操作，历史设备任务/硬件证据保留。
- 检索解释区分目标不同、条件变化、条件缺失、已确认匹配和未确认参考。受阻候选给出后端
  检查的核对/取消选项；条件明确且其他约定不限制时可选择仅本次关灯，并说明偏离原目标。
  不把 AUTO 当作默认替代，不擅自修改习惯，不根据模型猜测事实或授予权限。
- 当前受阻问题的自然条件回答可在核对后继续原目标；新计划重新检索所有共同约定，条件来源、
  策略指纹、账号/会话/设备、版本与有效期仍绑定。关系撤销清理派生核对与暂停引用。
- 演示 **240/240**（新增经验判断21）、既有 Harmony 静态 **31/31**。DeepSeek 四个固定场景
  实测通过，覆盖匹配、反转、重叠约定与原因未知；不是普遍语义准确率或实体完成证据。
- 应用契约/Schema/Python/Web 为0.6-draft1。未修改Harmony源码、固件、Gateway、IoTDA、
  Product Agent传输；云部署、虚拟家庭与新平板客户端仍为后续计划，尚未实现。
- 工程校验48项通过；浏览器实测条件核对、反转后重新规划与仅本次修正，长期场景不变，无JS错误。

## 2026-10-26 连续对话与有界目标恢复（应用 v0.5 / E1）

- 增加暂停/插问/恢复/取消与只讨论意图，状态仅引用同账号/会话有效来源，不保存自由聊天历史。
  恢复按原目标重新检查版本、设备、条件和策略，不继承授权、不延长有效期；UNKNOWN、已执行、
  取消或过期目标不重放。恢复按钮绑定最新暂停卡片，旧按钮不能改成另一个目标。
- 口语否定不反推相反动作；对照纠正复用原修正核对。条件澄清保留明确的本次场景请求，
  假设不能排队成未来动作；结束场景 AUTO 恢复不被默认 ON 覆盖。
- 演示 **219/219**（新增多轮 33）、Harmony 静态 **31/31**；DeepSeek 开发 6 段/20 轮与
  预留 8 段/29 轮通过，固定样本不是泛化准确率。本地规则预留 7 段/27 轮通过，两轮新说法未接住。
  报告绑定运行源码，后续有效期收紧由回归覆盖。一次旧 HTTP 大请求连接中止已独立及整套重验。
- 契约/Schema/Registry/Web/Python 为 0.5-draft1；固件、IoTDA、Gateway、Product Agent 和 Harmony
  传输不变。无云配置、烧录和实体操作；原云原生记忆、新 HAP 页面和正式实体链仍 NOT_RUN。
- 工程校验48项通过；页面恢复按钮、自然承接及取消不复活均经浏览器实测。两条限定本模块的
  ACTIVE 记忆记录假设恢复与结束目标覆盖问题，当前18 ACTIVE / 5 CANDIDATE。外部仓颉stdx
  缺失及既有CodeArts环境限制未解决，不声明新仓颉/HAP构建通过。

## 2026-10-26 多轮意图理解增量（应用 v0.4 / E1）

- 未说明保存范围的修改会先澄清「只改这一次 / 以后也这样」，按钮和自然短答都绑定最新的
  owner/session 澄清、5 分钟有效期、设备范围和场景版本；旧选项不能复活，选项不授予动作权限。
- 状态分句与请求问句分开核对；假设/引语/状态疑问保持未知。新状态在模型调用前停用旧条件，
  服务失败也不沿用过期理解；当前支持的口语灯光目标不会自动修改长期偏好。
- 后端新增问候/功能介绍及不支持调光的明确回复；模型上下文仅含最多 6 条结构化任务摘要和
  当前澄清标签，不保存整段自由聊天历史、不增加事实或授权。v0.3 既有任务幂等指纹保持兼容。
- 演示回归 **186/186**（本轮新增 31 项），Harmony 静态 **31/31**。DeepSeek 开发 12/12 与
  预留固定 12/12，提示词相同，报告各自绑定源码哈希；之后的规则兼容修改由回归验证，
  固定小集合不代表统计准确率。本地规则开发集 11/12，复杂口语仍需真实模型或明确表达关联。
- 契约、Schema、Registry、Web/Python 同步 **0.4-draft1**；Device Contract、Gateway、IoTDA、
  Product Agent 四接口及 Harmony 传输不变。无云资源写入、烧录或实体操作；历史硬件证据不提升。
  新增工程记忆 `personalization.condition-invalidation-precedes-provider`，限定本模块，16 ACTIVE / 5 CANDIDATE。
- 工程校验 48 项通过；浏览器完成按钮与自然短答、混合问句、条件确认和既有规则阻止动作的实测，
  未观察到 JS 错误，修复计划卡片追加后的滚动位置。环境 Doctor 仍缺外部仓颉 stdx，既有 CodeArts
  环境警告保留，不声明新仓颉或 HAP 构建通过。

## 2026-10-26 自然对话与真实 MaaS 增量（应用 E1）

- 新增带原话依据的 `dialogue_proposal` 与模型 Scene Decision 边界：情况、反馈、临时纠正、长期规则
  先核对，再写入相应记录。句中条件不会未经核对成为事实；确认理解不构成动作授权，后续计划是独立任务。
  同会话文字“确认”只核对 pending dialogue，不能批准设备动作。
- 临时条件按 owner/session/scene 绑定确认来源，最多 5 分钟，查询/使用不续期；新状态、疑问、删除、
  过期和版本变化会清理或阻止旧计划。拒绝未说明因果原因仍为 null/UNKNOWN，不自动长期化。
- `--understanding maas` 已实测华为云 MaaS `deepseek-v4.1-flash`：最小推理 HTTP 200、正确短答；
  调试后固定 12 例功能验收通过，覆盖新说法、条件反转、假设/疑问、拒绝和纠正。初测 5/8 及中间
  9/12、10/12 的结果保留，不作为未见分布准确率或任意自然语言保证。默认本地模式与真实模型模式明确分开。
- 模型只提出候选，不调用设备工具；输出必须满足结构、原话、否定范围和来源检查，失败不自动换模型或
  静默冒充成功。云端模式显式展示数据处理说明，密钥不进入源码/数据库/页面，运行时只保留进程内调用副本。
- 最终演示回归 155/155（新增对话 40）、既有 Harmony 静态边界 31/31、工程校验 48 项通过。
  新增限定工程记忆 `personalization.confirmation-parent-must-not-self-invalidate`，当前 15 ACTIVE、
  5 CANDIDATE；确认派生计划/规则只豁免当前父任务，其他旧计划继续失效。环境 Doctor 仍缺外部仓颉 stdx，
  不声明正式 HAP/仓颉构建通过。
- 现行契约、Schema、Registry、Python、Web、启动脚本和测试同步到 0.3-draft1。原 Device Contract、
  IoTDA、Gateway、仓颉和 HAP 未修改。Harmony 新 UI、正式跨端、AgentArts 真调用、原生云记忆和实体
  链仍未验收；下方段落保留上一阶段快照，其“尚不解析文本”不覆盖本节增量。

## 2026-10-26 个性化经历、共同空间与有界修正（E1）

- 原入口 `tools/finals_semantic_bridge.py --personalized` 在现有 dirty 开发上增量扩展：幂等 SQLite
  经历/显式反馈/候选规律、按 owner/场景/目标的三态检索、双方分别确认的关系和共同设备约定、
  两轮修正及重复签名停止、持久化阶段事件与来源图谱。保留原场景、别名、会话和四接口执行适配。
- 拒绝不自动成为永久规则；原因缺失为 null/UNKNOWN。候选需再次确认。当前只支持明确填写的
  `other_resting` 条件，不从文本或模型推断事实。明确反例排除旧约束，未知先澄清；已确认约束
  仅冻结动作，不擅自改目标。关系仅支持显式二人成员，不共享私人记忆或授予设备权限。
- 经验/关系/约定更新与撤销会失效未执行计划，授权前复核版本和策略；删除清理派生规律/检索/事件
  副本并防止旧任务保存复活经历。修正先冻结旧任务再生成独立待授权计划；工具失败和 UNKNOWN
  停止后续步骤，保留真实结果，不自动重放、回滚或称设备已修复。
- 本轮演示回归 115/115（新增 36）、Harmony 既有静态边界 31/31、Engineering Validator 48 项通过。8 个请求的无经验/确认经验
  对照：3 个需暂停候选从未拦截 3 降到 0，5 个反例误拦截 0；这是规则策略检查，无实体执行调用。
  Web 实际完成教学/反馈/候选确认/换会话条件未知暂停；完整边界见模块 README 和 0.2-draft1 契约。
- 证据仅为 E1 本地软件，默认设备未连接。完整模型经验理解、任意人际关系推断、多人组织权限、
  Harmony 新 UI、跨端融合、AgentArts/openJiuwen 真调用及本轮正式云/实体链均未验收。
  下方 2026-10-25“未实现”是当日历史计划，不能覆盖本节已有的有界软件实现；也不能据本节提升硬件证据。

## 2026-10-25 个性化本地软件增量

- 新入口 `tools/finals_semantic_bridge.py --personalized`（便捷启动 `demo/start_personalized.ps1`）：
  按服务端身份隔离的 SQLite 场景、教学草案确认、跨会话/重启恢复、临时覆盖、永久纠正、
  停用和删除、版本与有效期检查、幂等任务及执行中断 UNKNOWN。Web 提供记忆卡片、计划与实际依据。
  可编辑记忆图谱展示用户/场景/表达/目标关系；表达关联增删真实影响后续匹配、提升版本并失效旧计划。
  高亮绑定实际读取或确认，不代表模型内部神经网络。演示模块回归 79/79，既有 Harmony 静态测试 31/31。
- 当前规划器 `local_rules` 明确标注为受限离线语法；默认仅环回预览，设备未连接，绝不返回实体执行成功。
  AgentArts InvokeRuntime 适配器已实现并通过软件协议测试，**真实调用与平台原生记忆 NOT_RUN**；
  用户本轮确认尚未准备云端服务，先完成本地版本。openJiuwen 接入、Harmony 新记忆 UI 和互联网部署均未验收。
- 真实执行适配器只调用仓颉 Product Agent 四接口，显式授权后才执行；目前是本地软件上游证据，
  不代表正式 Gateway/IoTDA/实体链重验。硬件、固件、IoTDA 模型及现有活动设备分类未变。
- 旧决赛桥不再自动预置用户偏好；旧演示数据需显式开关。回家回答由真实记录生成，未接入目标明确为未执行；
  UNKNOWN 不再凭无新鲜度/身份信息的相同模式回读升级 SUCCESS，保留上游实际快照。
- 下方历史基线按原日期保留；旧“尚未实现/只有单份偏好”等描述不能覆盖本节的软件增量，
  本节同样不能提升历史硬件或云端证据等级。契约、验证命令与当前范围见 `tools/personalization/README.md`。


## 2026-10-25 已确认的后续开发安排（历史计划，增量实现见上）

- 继续在原星居 AI 上增量开发。先完成有来源、有条件的任务经历与反馈、检索及适用性判断，再重点实现人际关系理解和自我纠正。
- 经验来源包括真实任务、显式拒绝/纠正、用户说明的原因、工具与回读结果；一次拒绝不自动形成永久规则，未说明原因保持未知。现有 tasks/audit 不等于已实现经验学习。
- 人际关系阶段处理共同空间、明确提供的关系、共享约定和冲突；不把关系当权限，不跨用户读取私人记忆。该模块尚未实现。
- 自我纠正阶段依据反馈、约束冲突及结果发现问题，提出修正、重新校验/授权并核对结果；已有用户手动纠正场景不等于自动纠错完成。该闭环尚未实现。
- 最终网页展示真实检索、条件筛选、计划、授权、执行/回读和反馈事件。现有图谱只覆盖结构化场景/表达关系，完整经验与决策事件展示尚未实现，不表述为模型内部神经网络。
- 新模块最终接回原鸿蒙对话/语音，与网页共用身份、记忆和任务；保留 Product Agent 四接口与执行授权边界。完整融合、真实模型调用和新能力实体闭环仍待验收。
- 详细依赖、拟议契约和验收矩阵见 [ROADMAP](ROADMAP.md#2026-10-25-个性化空间智能体增量路线)，接手入口见 [HANDOVER](../HANDOVER.md)。本节仅同步开发决定，不修改现有设备、Registry、工程记忆或能力证据等级。

> 更新日期：2026-09-02（重验基线 2026-08-24/08-31）。状态只描述当前证据支持的范围。

## 已完成

- 2026-09-15 平板语音链路（刘川，Harmony 端）：新增 `harmony/entry/src/main/ets/voice/`（`VoiceDeployment`、`MicrophonePermission`、`MicrophoneSource`、`RelayAsrClient`、`MicrophoneCommandRecognizer`、`WakeWordDetectors`）与对话界面「语音（小星）」卡片。链路固定为：受控注入 relay 地址/局域网令牌（环回地址、缺配置、短令牌一律 fail closed）→ 运行时申请 `ohos.permission.MICROPHONE` → 采集 16 kHz/单声道/S16LE（40 ms 帧）→ `ws(s)://` + `Bearer` relay 客户端（令牌不写日志）→ 最终文本经 `submitVoiceText()` 走既有 `AgentClient.submitRequest()` 四接口，未新增 Voice Agent，也不绕过授权/任务/回读。Harmony 静态测试 25 项通过（新增 9 项语音边界断言；另修正上游过期断言 `EnvironmentCard`→`EnvView`，并把函数式测试改为 `unittest.TestCase` 使 `discover` 真正执行）；ArkTS 类型检查与 unsigned HAP 构建通过：stamp `20260915-214152`，`entry-default-unsigned.hap` 479,812 B，sha256 `24751d49c4f844985cb0285752c7fbb42c6246b2df853aad2c980b451178a45b`，证据 `.local/harmony-build/voice-20260915-214152/`。**未验证（NOT_RUN）**：平板真机麦克风授权与采集、唤醒词“小星小星”（native KWS 桥未构建，当前为显式手动唤醒）、平板 → 电脑 Wi-Fi relay/SIS 真实识别与端到端时延、HAP 安装。

- 2026-09-03 凌晨固件修复（约束：room 任务不回归）：将 env SLE 摄取整体移入独立 `EnvBridge` 任务（隔离版 sha `a87c3409…`，build `ROOM_NODE-20260903-001228-479de0f7`）。实测 150 秒：env 接入后 **room 主任务心跳/周期状态/云上报全程正常**（boot-837a250f42be0367，seq 1→68，PUBLISH rc:0）；EnvBridge 任务仍被 SLE 栈问题停掉（`ENV_DEVICE_JSON` 未出），但已完全隔离不影响 room。另验证完整 ROOM_NODE 在 WiFi 已连下仍停摆，排除"WiFi 扫描共存"假设。当前板上固件=隔离版。

- 2026-09-02 深夜实链 E2E（灯控链，含云端与平板授权）：REDMI K80 热点同网后，room 板（SLE-G-禁用稳定版）Wi-Fi 连上并 `IOTDA_MQTT_CONNECTED`；Gateway 以 `control_owner=agent` Serve（PID 记录于 `.local/gateway/`），Product Agent `0.0.0.0:8790`；平板 R901（UDID `98210043…`，10.231.6.14）经 hdc 装签名 HAP `com.xingshan.jiebangguashuai`（API 23），用 hdc `rport tcp:8790` 反代经 USB 访问 Agent；平板首页 REMOTE 按钮 → 授权 → Agent → Gateway → IoTDA → 板子 `set_control_mode REMOTE` 回读成功（seq 576）；随后经同款四接口执行 `开灯→power=ON`、`关灯→OFF`、`恢复 AUTO`（seq 594 等）全部 SUCCESS 且真实回读。灯控实体命令链 E5 证据成立（凭据仅存 `.local/cred` 与 `.local/chain-tokens.json`，不回显）。env 温湿度因 SLE 集成 bug 仍未上链。

- 2026-09-02 深夜固件排查（R2/R4 授权烧录 6 次）：ROOM_NODE 主循环在 env T 的 SLE 链路建立后约 1–2 秒停止（5 次启动可复现），已逐项排除 blinky 抢占 GPIO7、OLED I2C、MQTT 离线队列；**禁用 SLE G server 后 app 60 秒以上稳定** ⇒ 停摆由 SLE G server/链路活动触发（机制未定位，需 SDK/驱动级调试）。已保留两处真实修复：overlay 显式关闭 `SAMPLE_SUPPORT_BLINKY`、`device.json` map 加 `blinky_demo` 禁止护栏；`smart_room.c` 已还原（无探针）。板上当前为 SLE-G-禁用稳定版（sha `f4a8ad84…`），仓库源码最终 ROOM_NODE artifact 重建于 `.local/ws63/evidence/build/`。详见 `hardware/ws63/NOTES.md`。

- 2026-08-29 当前 HEAD（已并入上游 `0e128d5` 的 agent/harmony 更新）重验：`agent/build.ps1 -Tests` 整体退出码 0——Product Agent `--serve` 四接口 localhost HTTP 黑盒 PASS（错误 Agent Token、未授权/拒绝不触达 Gateway、主体不匹配、冲突/重复 request_id、UNKNOWN、异构快照边界）；`agent_tests.exe` 三场景 + RealGatewayAdapter 51/51 + ProductAgentService 18/18 全 PASS；Planner→HTTP fixture 闭环、control-owner 守卫、回读不确定性守卫与代理绕过 OK；诊断 relay 准入（默认禁用、显式回环 opt-in、非回环拒绝）PASS。Harmony 边界测试 12/12 PASS；当前 HEAD 新页面在 ASCII 副本 `C:\Users\Kealy\Desktop\jbg-harmony-build` 重建 HAP 成功（`entry-default-unsigned.hap`，sha256 `6c19ff8e…`，未签名），产物同步到 `.local/harmony-build/`。以上均为 E1 软件证据；实体链状态不变：WS63 离线、正式 Gateway Serve 未启动、Product Agent 未连接正式 Gateway。
- 2026-08-31 真机调试推进：鸿睿创智志鸿1号平板（R901，OpenHarmony 6.1.0.31，API 23，UDID `048e20d4…`）已通过 hdc 连接识别；`compatibleSdkVersion` 由 `6.1.1(24)` 调整为 `6.1.0(23)` 匹配设备并构建通过（HAP sha `e87deff6…`）。真机拒绝未签名 HAP（`no signature file`）；本地已用 SDK hap-sign-tool 生成密钥库/CA/应用证书/profile 证书并签出合法 profile p7b（关键字段 `development-certificate`、`debug-info.device-ids`），但 sign-app 对标准 PEM 存在 URL-safe base64 解码限制（`Illegal base64 character 20`），hvigor OpenHarmony 签名需 DevEco 自动签名生成的加密材料——待 DevEco 自动签名后即可安装真机。平板当前未连 Wi-Fi（`Network unreachable`），真机访问 Agent 需与电脑同网并绑 `0.0.0.0`。
- 2026-08-29 Web UI 设计原型（`tools/agent-web-console/index.html`，HTML/Tailwind/JS 单文件横屏仪表盘，已入库；桌面副本 `agent控制台-仪表盘v2.html`）保留全部核心文本与四接口语义；真实模式经本机 CORS 转发代理（`tools/agent-web-console/cors_proxy.py`，仅绑 `127.0.0.1`，不修改 Agent 内核）实测跑通：health / requests → PENDING_AUTHORIZATION / authorizations → SUCCESS / tasks 回查 / snapshot 均正常，CORS 预检与错误 Token 401 正确；一键拉起脚本 `tools/agent-web-console/start-web-real.ps1`，部署 Token 存 `.local/agent-web-token.txt`（gitignored，不回显、不入库）。原型仅用于本地 UI 设计与验证，正式产品链路仍是 Harmony HAP ↔ Product Agent 四接口。
- 华为云凭据已配置到 `.local/cred/`（外部注入，不入库、不提交），并通过只读 `Doctor` 验证：IAM token、IoTDA 设备查询与影子回读均成功；`SmartLight_01` 的 cloud_device_id / product_id 映射与云端返回一致；正式 Gateway 所需配置已生成于 `.local/gateway/config.json`。
- 正式 Gateway 应用侧 MQTT 双 Topic（`sensor_data` / `device_contract`）只读订阅验证通过（`listen` 25s：broker 连接与订阅建立成功；设备离线期间 0 消息）。
- 全量软件回归于 2026-08-24 新鲜重验通过：Engineering Validator 48 项与 Harness 单测 30/30、Gateway Python 单测 74/74、Node 契约检查 21/21、Agent RealGatewayAdapter 51/51 与 Planner→HTTP fixture 闭环、ws63 无硬件回归 8/8、非默认诊断 relay 10/10（health/snapshot/REMOTE→ON 命令/幂等重放/SSE+心跳/501/device_id 400/代理绕过）及默认 8080 就绪、`project_doctor` 全绿。这些均是各自的软件/本地证据，不能合并推导实体 E2E。
- Device Contract v0.1-rc1 与 JSON Schema 已固定在 `book/contracts/`。
- WS63 `v0.2.2` 已完成 PIR、光敏、RGB、OLED 驱动、本地 AUTO/REMOTE、Wi-Fi 和 IoTDA MQTT 集成。
- 实板已连续验证启动、NTP、MQTT、属性上报、命令响应、设备影子、PIR x 明暗四状态，以及 Gateway 的 `REMOTE -> ON -> OFF -> AUTO` 和 presence 双向策略闭环。
- 构建、Memory 检查、烧录确认、双 RESET、实时串口监督和云端验收流程已固化；COM3 于 2026-08-23 只读复核为现有 `room_node_01`，属于受保护基线，不能分配给任何尚未完成实体绑定的新设备。
- Agent 的契约模型、MockDeviceAdapter、Planner、Tool、FailureRouter、Memory 与三类场景测试已迁入 `agent/`。
- Agent `RealGatewayAdapter` 已使用 Cangjie stdx HTTP/SSE 实现正式 Gateway 映射；支持 Bearer Header、严格 localhost URL、代理绕过与目标端口校验、错误状态保守映射、SSE 心跳/分片/重连校准、并发与回调自退订及随机会话 `request_id`。`--real-command` 会在 Planner 前通过 `/health` 强制确认 `control_owner=agent`，否则不发送命令 POST；正式 Gateway 也会在 POST 边界重新检查控制权，非 Agent 模式在 executor 前返回 409 并关闭连接。
- Agent 提供 `--real-state`、`--real-events`、`--real-command` 显式入口和 `agent/run.ps1` stdx 运行包装器；Planner → Tool → stdx HTTP → localhost 假 Gateway → 回读的软件闭环已完成，未连接正式 Gateway 或实体设备。
- 非默认诊断兼容 relay（`agent/src/api/agent_http_server.cj`）已实现：默认绑定 `127.0.0.1:8080`，通过 `RealGatewayAdapter` 转发 `/health`、设备 snapshot/commands/events SSE，并在正式自治链未建立时对 `/api/v1/autonomy/confirm` 返回 501。localhost 10/10 冒烟覆盖 REMOTE→ON、回读、幂等、SSE+心跳、错误 device_id 和代理绕过；它不是正式产品入口，不能替代 Product Agent 的 requests/authorizations/tasks/snapshot 四接口或绕过授权。
- Harmony 已补齐 Stage 模型工程、受控 Want 参数注入与正式 Product Agent 四接口客户端；12 项静态边界测试、ArkTS 类型检查和 unsigned HAP clean build 为 E1。另保留非默认诊断 relay 兼容路径的 SSE 有界退避重连、3 秒轮询兜底和 501 如实提示 hardening；该兼容路径不改变正式产品边界。
- Gateway 已实现 IoTDA 双 Topic、RC1 Schema 校验、状态新鲜度、持久幂等、标准命令 ACK/影子回读和 localhost HTTP/SSE Agent API。
- Gateway 已实现 `control_owner=presence_policy|agent`：Agent 模式不切 REMOTE、不运行 presence 策略，也不自行发灯控命令。
- Gateway 停机软件安全链已覆盖：先关闭命令接纳、拒绝 partial-body、排空已接纳命令；HTTP 清理异常仍排空；等待 presence worker 确定退出后再恢复 AUTO；启动异常事务回滚；AUTO 未确认或关键清理失败时非零退出并保留 status/evidence。
- IoTDA `smarthome` 已精确对齐为 `power/presence` 与 `set_light/set_control_mode`；课程遗留模型字段已清理，路由规则 `jbg_device_contract_v1` 已激活。
- Engineering Harness 已建立 Device Manifest、Capability/Interface/Environment Registry、EngineeringTask/Result/Memory Schema、项目 Rule、6 个项目 Skill、结构化 Engineering Memory、Validator 与 Doctor；仓库内项目资产已通过软件校验。2026-08-24 的真实 Launcher evidence `20260824-143857-2d4f13c18ab3` 完成 Launcher → 严格 Doctor → CodeArts Runner → checker 全链 PASS；CLI `26.8.8`、session `ses_fcd815e86ffer5RHzFOGXwrq11` 实际加载 `inspect-aiot-project` 与 `verify-engineering-change`，72 个 JSONL 事件、6/6 白名单命令、30 次 read、18/18 必读覆盖、无写工具及 11 组 Git 完整性均通过。12 个 truncated read 事件均由连续续读闭合，`incomplete_truncated=0`。凭据只在本机受控进程中临时注入并完成值扫描与清理；该结论只绑定本轮只读调用，不代表永久认证状态。
- Harness 已提供通用 `CREATE_DEVICE` 与 `EVOLVE_DEVICE` 模板及纯内存语义自测。仓库不预置下一台设备的名称、能力、硬件、接口、拓扑或云映射；这些信息只在用户向 CodeArts 提交具体任务后由 Gap Analysis 发现并生成草案。
- 用户已向 CodeArts 明确提交 `env_node_01` 温湿度节点目标。CodeArts 完成一次 `PLAN_ONLY` 和一次仅限 R1/R2 的 APPLY；完整 CLI JSONL、授权提示、Git patch 与未跟踪文件快照保存在忽略目录 `.local/codearts-device-evidence/`。这证明 CodeArts 能加载 Harness、生成文件并运行校验，不证明生成的业务实现正确。
- CodeArts 初稿已经过独立事实纠正和真实实现替换。Gateway 的 `devices[]` 路由现已接入正式 Config、Runtime、MQTT 与 API；当前完整回归为 `74` 项 Python 测试加 `21` 项 Node 契约检查。状态、事件和只读环境命令按 logical route 隔离，错误 Schema、Topic、cloud envelope 和未知设备会被拒绝。这是 E1 软件证据，未接入新的真实云映射或环境节点。
- 历史 CodeArts CLI 26.8.8 会话 evidence `20260824-051300-harmony-preflight-codearts`、session `ses_fcf8828a7ffez7TnAKGxe7mt83` 的 raw JSONL 仍证明 70 个事件、14/14 条精确白名单命令退出 0、无写工具、唯一会话、session export、凭据值扫描和原仓库/副本 11 组 branch/HEAD/status/diff/tree 一致；模型最终报告两处“15 条”仍是计数口误。但按新 runner 规则复核，12 次 read 中 `env_node_01.result.yaml`、`engineering/memory/records.yaml`、`engineering/registry/interfaces.yaml` 三项同时为 `status=completed` 与 `metadata.truncated=true`。因此旧 checker 的 PASS 已降为 `LEGACY_CHECKER_PASS / CURRENT_POLICY_INCOMPLETE`，只作为历史失败经验保留，不能再支持四层 `ALL_MATCH` 或当前完整 Harness PASS；独立本地构建/测试的 E1 不受连带降级。
- 仓库已新增固定 canonical prompt/allowlist 的公共入口 `engineering/tools/codearts-runner.ps1` 与持证入口 `engineering/tools/codearts-env-launcher.ps1`。Launcher 严格解析 ignored、当前用户独占 ACL 的三键文件，先跑严格 Doctor，再向受控 child 投影显式最小环境；它不从聊天、session、终端历史或旧日志恢复凭据，且只能清除自身和受控 child，调用者 Shell 需另行清理。Runner 在 ignored 隔离 clone 中默认使用 sandbox；只有显式 R2 例外才允许 isolated auto，且 checker 与环境 allowlist 都不是操作系统级文件、网络、串口、子进程或外部副作用安全边界。每轮用 nonce/session 核对精确任务、CLI 版本、workspace、canonical 附件、Skill 顺序、精确命令清单、全部工具终态、truncated read 的连续续读闭合、最终 sentinel、凭据值标记和 source/copy Git 完整性；run 与 export 在同一短生命周期持证 worker 中完成。真实 receipt 已记录当前用户独占 ACL、显式子环境白名单、Doctor 120 秒与 Runner 1800 秒超时配置、退出码传播及凭据清理；源码已实现超时后的进程树终止，本轮 `timed_out=false`，因此不把超时分支本身冒充实测证据。超时配置与终止实现已具备，不再列为后续能力。当前仍只支持 `READ_ONLY_AUDIT`，未实现 APPLY_R1_R2、允许变更路径、结构化 Agent request/receipt、完整命令 stdout receipt 或 Product Agent 自动调度。
- Engineering Memory 当前为 14 条 ACTIVE、5 条 CANDIDATE。新增凭据最小传播边界，expanded Git inventory 和 fresh-clone/runtime readiness 分离保持 ACTIVE；多 actor 归因因尚无 APPLY receipt 闭环保持 CANDIDATE，与 Windows 搜索子进程 EPERM、APPLY single-writer 和中断不回滚一并隔离。CANDIDATE 仍不参与任务检索，任何记录都不能补写设备事实或授予 R3/R4。活动 Result 已补齐当前 162 个展开后的 Git 可见路径；Validator 仅在活动 Result 的 VERIFIED clean baseline commit 仍等于当前 HEAD 时执行 `files_changed` 与 `git status --porcelain=v1 -z -uall` 的集合等值门。
- Cangjie Product Agent 已实现 `--serve`、独立 Agent/Gateway Token、请求/授权/任务/快照四接口、主体绑定、幂等冲突、UNKNOWN 保守语义和进程内 TaskStore；`agent/build.ps1 -Tests`、正式 service 单测与 localhost HTTP 黑盒均通过。它尚未连接正式 Gateway、IoTDA 或实体设备。
- WS63 已以真实外部 SDK 对 `ENV_NODE` 和 `ROOM_NODE` 分别执行 clean build。修复后 ENV build `ENV_NODE-20260824-043119-f2ab33a3` 的 map 只含 `env_node/aht20/env_wire_codec/sle_env_client`，固件 SHA-256 为 `0a13e934848fabd6e45d6006f6b3d23f80bc247cf81eba136458ac207a2a06a2`；ROOM build `ROOM_NODE-20260824-043313-5f76f27e` 的 map 含 `smart_room/device_runtime/env_wire_codec/sle_gateway_server/iotda_mqtt/Paho` 且排除 ENV 入口，固件 SHA-256 为 `8f9f553887038c33844a7ff719ec2a7583da3a90a3a0623f3a2560d3e3153186`。两者均只有 E1 构建证据，未烧录。
- WS63 PowerShell 工具链已统一显式按 UTF-8 读取 JSON/结构化文本，并兼容 Windows PowerShell 5.1 将原生 stderr 包装为 `ErrorRecord` 的行为；构建成败仍由原生退出码与 map 守卫决定。新增回归同时覆盖 PowerShell 5.1、PowerShell 7 和复制后的 Build workflow，修复后的 ENV_NODE/ROOM_NODE clean build 均通过。这是可复用的 E1 工具链证据，不提升任何设备能力或实体等级。
- Harmony 页面与完整 Stage/HAP 工程只消费 Product Agent 的 requests、authorizations、tasks、snapshot 四接口，不含 Gateway URL/Token、SSE、WebSocket、IoTDA 或底层 Command JSON。EntryAbility 通过受控 Want parameters 注入 Agent 地址、Token、principal 与逻辑设备 ID；12 项静态边界测试、ArkTS 类型检查和 clean build 通过，生成 `harmony/entry/build/default/outputs/default/entry-default-unsigned.hap`。每轮 raw SHA 只绑定该次 preserved artifact 与构建日志；HAP ZIP 元数据会使跨构建哈希漂移，当前不声明 reproducible build。证据仅适用于 DevEco Studio 6.1.1 / Hvigor 6.24.4 / HarmonyOS SDK 6.1.1.125 API 24 的 E1 unsigned build，不声明任意 OpenHarmony 发行版兼容、签名、安装、真机网络或实体闭环。
- Harness 已新增纯离线、确定性的 R3 Cloud Change Plan 与 R4 Device Deployment Preflight Schema、生成器和 Validator 门，15 项测试通过。当前示例分别保持 `BLOCKED / NEEDS_DECISION / apply=false` 与 `BLOCKED / apply=false`，所有 cloud、Gateway、串口、PnP、烧录、复位和实体动作字段均为 `false`；它们只是未来申请精确绑定授权的材料，不是 AuthorizationGrant 或执行证据。
- `engineering/scenarios/actuator-evolution-demo.md` 已保存通用 fan/relay EVOLVE 蓝图；因 `env_node_01` 仍为 UNBOUND 草案且不在活动 Device Registry，当前状态严格为 `DEFERRED_PRECONDITION`，不得创建第二个 active task，也不得预设风扇、继电器、电气规格或 GPIO。

## 部分完成

- Agent RealGatewayAdapter、Product Agent HTTP 四接口与诊断 relay 目前都只有 localhost fixture/黑盒的 E1 软件验证；诊断 relay 的 10/10 结果不能替代 Product Agent 授权链。尚未执行 Product Agent → 正式 Python Gateway → IoTDA → WS63 的真实命令、环境读取或事件 E2E，TaskStore 也仅在服务进程内存中持久。
- Product Agent 尚未生成结构化 CodeArts run request、启动公共 runner、消费 receipt 或把其结果原子写回 EngineeringResult；当前公共入口仍是开发者/监督器工具。
- 正式运行时拓扑固定为 `OpenHarmony ↔ Product Agent 四接口 ↔ Gateway ↔ IoTDA/设备`。OpenHarmony—Agent 契约仍是 `0.1-draft1`，尚未经过部署和端到端错误语义验证，也未冻结为 RC；非默认诊断 relay 只用于兼容与排障。
- 正式 Gateway `Serve` 运行时实例尚未启动：停止路径会尝试恢复 AUTO，且设备离线时无数据可读；待硬件上电并取得授权后验证。
- Gateway 新增的停机异常路径只有确定性软件测试；尚未在实体设备上执行断网、超时、进程中断和恢复失败注入。
- Harmony 已有可 clean build 的 Stage/HAP 工程、Product Agent 四接口边界和 unsigned HAP E1 证据；诊断 relay 兼容路径还通过 SSE 有界退避重连、轮询兜底、501 语义及 ASCII 副本构建验证。仓库非 ASCII 路径触发过 hvigor `00306003`，但这些软件证据均不能替代签名、目标 API 兼容、安装、受控部署参数、真机网络、Product Agent 互操作或实体闭环。
- 当前活动工程任务是 `env-node-01-sle-bridge-20260824`。`env_node_01` 仍为 `UNBOUND`，只存在 `engineering/examples/env_node_01.manifest.yaml` 草案；它不在活动 Device Registry，也不在 `book/project.json.physical_devices` 中。`room_node_01` 的活动 Manifest 继续描述已验证的 SMART_ROOM/DIRECT_IOTDA 基线，目标 SLE G 演化另存为 draft Manifest。
- 通用环境读数契约为 `0.2-env-draft1`，Harmony/OpenHarmony—Product Agent 契约为 `0.1-draft1`。两者已完成 2026-08-24 E1 兼容审查，但因云表示、签名安装、真机部署和端到端错误语义仍未知而保持 DRAFT。
- Gateway 多设备 Runtime、异构 Schema 和 SLE 归属逻辑已达到 E1，但 `env_node_01` 没有已授权的 IoTDA 产品/服务/cloud ID，真实 bridge envelope、设备离线和 SLE 断链均未验证。
- Cangjie `get_env_state`、profile 分流、RealGatewayAdapter 与 Product Agent 读取路径已构建并通过 E1；目前数据来自 fixture，不能宣称温湿度能力已成立。
- WS63 的 AHT20、SSAP Client/Server、36 字节 versioned wire frame、队列和重连代码已进入双 profile 构建；真实传感器型号/接线、板间配对、帧传输、断链恢复、启动标志和读数均未验证。
- OLED 驱动返回 `oled=ready`，但页面仍需人工目视确认。
- 30 分钟稳定性与实体影像证据尚待补充。

## 未完成

- OpenHarmony → Product Agent 四接口 → 正式 Python Gateway → IoTDA → 现有 WS63 → 回读 → Product Agent → OpenHarmony 的实体 E2E；
- Harmony/OpenHarmony—Agent 与 env-sensing 契约的 RC 冻结、HAP 签名/目标 API 兼容/安装、受控部署配置和真机展示；
- `env_node_01` 云表示所需的 strategy、当前快照、期望模型与完整受影响 inventory，重算 plan 后的精确绑定授权、R3 应用和云端回读；
- `env_node_01` 的 asset、确切板型/硬件版本、串口/PnP、逐资产结构化 BUILD_SUCCESS/map 结果，重算 preflight 后的精确绑定授权，以及 ENV_NODE/ROOM_NODE 烧录、启动身份、AHT20 真实读数、SLE 配对/传输/断链恢复与 Gateway 真实环境快照；
- 实板故障降级与恢复注入；
- `env_node_01` 的物理 asset、确切板卡/传感器型号、接线、串口、已烧录固件哈希、云表示与真实链路尚未绑定或验证。
- 设备 `SmartLight_01`（room_node_01/A01）已升级为 ROOM_NODE 固件并在 COM9 启动，但当前 Wi-Fi 扫描 0 AP（配置热点不在范围/未开），云端状态仍 OFFLINE；实体数据流待热点可达后验证；

## 当前工程门

1. room 板 A01 当前实况：**板上运行 SLE 摄取隔离版（sha `a87c3409…`）**——room 灯控/状态/云上报在 env 链路存在时已验证无回归；EnvBridge 任务仍待 SLE 栈根因修复（env 数据面未通）。对该板任何烧录/复位/正式命令仍需本轮单独精确授权；串口每次连接先做 PnP 复核。
2. 当前任务由用户明确提交后才建立，分类为 `env_node_01 = CREATE_DEVICE`、`room_node_01 = 关联 EVOLVE_DEVICE`。草案不得晋升为活动设备事实；后续新任务仍不能从本任务示例推断设备。
3. Agent 实体链验证必须以 Gateway `control_owner=agent` 启动，并在单独授权后执行；结束时确认 AUTO 恢复。
4. 后续任何云端写操作需要绑定重算后 Cloud Change Plan ID 的新 R3 授权；每次烧录、复位或实体刺激需要绑定确切资产、固件和 Device Deployment Preflight ID 的一次性 R4 授权。离线 artifact 本身不构成授权。
5. 正式产品主链路只能是 `OpenHarmony ↔ Product Agent requests/authorizations/tasks/snapshot 四接口 ↔ Gateway ↔ IoTDA/设备`；人工只读诊断可以直接访问 Gateway，但不得作为 E5 或正式界面实现。
6. 2026-09-02 已按单次授权完成 room 板 A01 的 ROOM_NODE 烧录与双板 SLE 联调（R4 部分完成）；env 板烧录、云端 R3、Gateway 正式 Serve、平板 HAP 安装仍未授权。下一门：修复 room 主循环疑似停摆（代码级排查 + 重算/重烧授权）、补齐 env_node_01 资产与 R3/R4 输入后再申请精确绑定授权；在此之前不修改云、不烧录 env 板、不启动正式 Gateway、不进行新的实体刺激。fan/relay 演示继续保持 `DEFERRED_PRECONDITION`。
7. 非默认诊断 relay 只能用于 localhost/受控排障，不得替代 Product Agent requests/authorizations/tasks/snapshot 四接口，不得把命令兼容入口当成授权或正式产品路径。
8. 华为云凭据仅存于 `.local/cred/` 与 `.local/gateway/config.json` 等 Git 忽略位置，不回显、不提交。

固件身份、端云证据和复盘见 [`../hardware/ws63/NOTES.md`](../hardware/ws63/NOTES.md)。
