# 当前状态

> 更新日期：2026-10-21。下方旧记录按各自日期保留；状态只描述当前证据支持的范围。

## 2026年10月21日 软件实施状态

- 当前工作基线为 finals/integration 的 faf62ae；本轮为 R1/R2 软件实施，没有云端写入、烧录或实体控制。
- 仓颉1.0.0及stdx1.0.0.1在本机外部配置，SDK SHA256已与官方发布值核对；`engineering/tools/agent-env.ps1` 注入ignored本机配置并构建、测试，原Agent四接口、授权、Planner、UNKNOWN与回读软件回归通过。
- 新服务接口及SQLite CAS存储已实现：创建、用户/客户端绑定确认、未来窗口保存授权、显式EXECUTE、拒绝、步骤结果、重启恢复和精确动作幂等。接受动作先存RUNNING栅栏与来源/时间收据再调用原Planner；中断遗留状态转UNKNOWN，不自动执行或重发。
- 两个独立CLI通道与真实仓颉/Gateway/SQLite的12组软件集成已通过，覆盖跨端确认、精确重试、重启恢复、超时与拒绝；设备输入和执行仍是明确标注的E1 fixture。未来自动调度、汽车适配、Wear Engine/Android伴侣端尚未实现。
- Harmony部署中旧地址/Token/原机签名默认值已迁移；新增服务面板通过独立服务凭据调用Agent，支持创建、查询、确认、拒绝与窗口内执行，未绕过原授权回读链。实际ServiceClient.ets转译后的24组行为测试及Harmony全套41项通过，这不等于ArkTS类型检查或HAP构建。本机缺DevEco/API23 SDK、sherpa_onnx HAR与配套KWS模型；HAP构建尝试停在工具发现阶段，迁移后的类型检查、构建、安装和真平板交互均NOT_RUN。
- CodeArts原Skill、只读Runner与PLAN_ONLY入口保留；修复提权Windows创建凭据文件时的属主差异，在同一独占句柄上先验证当前用户属主和受保护ACL再写入，工程测试30项通过。本轮未调用真实CodeArts服务。旧env任务仍PARTIAL，未伪标完成、未建立第二个活动设备任务。
- 本轮最终证据位于ignored `.local/startup/implementation-closeout.json`：Agent完整构建/回归通过（含新增8项），Gateway/demo/CLI共147项及69个子测试通过，Engineering 30项及9个子测试通过，Harmony 41项通过；Validator 48项通过。软件验证不能替代实体闭环验收。

以下为日期标注的历史记录；其中仅内存TaskStore指旧四接口，不包含本轮新增持久服务。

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
