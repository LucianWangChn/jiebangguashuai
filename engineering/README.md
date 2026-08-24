# Engineering Harness

本目录保存 CodeArts/Codex 执行设备工程任务时可复用的机器可读事实与结果格式。它不保存凭据、本机绝对路径或原始硬件日志。

## 分层

| 内容 | 位置 | 作用 |
|---|---|---|
| 当前设备事实 | `registry/devices/*.yaml` | 描述实体节点身份、硬件、固件、协议与证据状态 |
| 当前能力 | `registry/capabilities.yaml` | 判断需求能否由已有能力完成 |
| 跨层接口 | `registry/interfaces.yaml` | 定位 Firmware、IoTDA、Gateway、Agent、Harmony 的边界 |
| 外部环境 | `registry/environments.yaml` | 声明 SDK、工具链、凭据等仓库外依赖及发现方式 |
| 工程记忆 | `memory/records.yaml` | 隔离候选经验，并保存已归因、脱敏、验证且带适用范围的活动经验 |
| 工程任务 | `templates/*.yaml` | `CREATE_DEVICE` / `EVOLVE_DEVICE` 的统一输入 |
| 计划演练 | `examples/*.task.yaml`、`examples/*.manifest.yaml` | 仅在用户提出具体目标后保存可校验的 `PLAN_ONLY` 任务和 Manifest 草案，不预置下一设备或演化目标 |
| 工程结果 | `schemas/engineering-result.schema.json` | 区分构建、软件、云端和实体证据 |

事实冲突时依次参考：现行代码和新鲜实测证据、`book/CURRENT_STATE.md`、`book/project.json`、目标模块文档。不能可靠确定的值保持 `UNKNOWN`。

Evidence 的 `E0` 到 `E5` 含义以 [`../book/ROADMAP.md`](../book/ROADMAP.md) 为唯一来源：静态/软件证据不能替代烧录、真实链路、实体行为或完整端到端闭环。

Harness `1.1` 要求关键身份、固件、契约和云字段使用带 `value/status/source` 的事实对象。`UNKNOWN` 与 `NOT_APPLICABLE` 的值为 `null`；草案 `logical_device_id` 可以作为仓库分配事实成立，但实体绑定仍必须明确为 `UNBOUND`。Capability 的 `ABSENT` 条目使用 `provider: null`，其中 `VERIFIED/ABSENCE` 只证明当前仓库不存在该能力。

## 推荐流程

1. 只检查 `registry/devices/` 的活动 Manifest：目标不存在为 `CREATE_DEVICE`，存在为 `EVOLVE_DEVICE`。示例草案和 `ABSENT` Capability 不参与存在性判断。
2. 使用 `.codeartsdoer/skills/inspect-aiot-project/` 记录 Git baseline、dirty 范围，并以现行源码核验 Registry 和状态文档的语义一致性。用户给出具体目标、当前事实明确后，才按 scope/applicability 检索匹配的 `ACTIVE` Engineering Memory，并报告采用的 memory ID 与命中条件；其他状态一律不检索。
3. 信息不足时生成 `PLAN_ONLY`：只写 Classification、Baseline、Source Consistency、Context、Gap、Manifest draft、Topology/Cloud decision、Impact、Plan 和 Acceptance Matrix；SDK 示例只能作为 `PARTIAL` 候选。
4. 在实现前选择直连 IoTDA、SLE T/G 桥接或本地拓扑，并独立决定云设备表示、产品和服务。产品级 exact replace 必须列出全部受影响设备和兼容证据。
5. 多设备范围至少规划状态、事件、命令、故障和云映射隔离；SLE 另需桥接归属与链路故障隔离。
6. 进入实施后按 R1 仓库修改、R2 构建测试、R3 云端变更、R4 烧录或实体操作逐级取得授权与证据。
7. 接口字段或传输变化时使用 `propagate-interface-change` 覆盖所有生产者和消费者，最后使用 `verify-engineering-change` 核对证据等级。任务若产生了已归因、已验证且非显然的经验，再使用 `record-engineering-memory` 去重并沉淀。

仓库只保留通用 `CREATE_DEVICE` / `EVOLVE_DEVICE` 模板。具体目标、能力、候选 SDK 与草案必须从当轮用户需求和新鲜事实生成；不得把上一次演练或示例当作下一设备知识。`book/project.json.active_task` 为 null 时，Validator 会递归拒绝 `engineering/examples/` 下的任何文件；非空时必须同时记录 `task_id` 与仓库相对 `task_path`，且它们必须与目录中唯一的当前 `*.task.yaml` 一致。具体草案只能在当前用户任务绑定后生成。

EngineeringResult 必须记录 `execution_mode`、目标设备、请求能力、结构化拓扑/云快照和授权证据。`PLAN_ONLY` 不能宣称完成或记录 R3/R4 副作用；`COMPLETED` 的 build/test/software/cloud/physical 与验收行只允许 `PASS` 或 `NOT_APPLICABLE`，并且至少有一项真实 `PASS`。

Engineering Memory 与 `agent/src/memory/` 的运行期事件记忆不同。已脱敏且问题边界明确、但根因或解决办法尚待验证的观察可以进入隔离态 `CANDIDATE`；只有根因成立并具有通过或已观察的 E1+ 证据才能晋升 `ACTIVE`。它低于新鲜实测、现行源码、活动 Manifest、Registry 和当前状态，只能提示检查项，不能补写设备事实、提升能力状态或授予 R3/R4 权限。

每项证据独立记录 kind、E0-E5 level、仓库相对 source、精确 locator、断言、结果、校验时间和 repository revision。提交证据绑定 Git commit；未提交证据绑定 baseline commit 与当前文件 SHA-256；E2+ 另绑定由持久来源明确记载的脱敏 evidence ID 或固件哈希。Validator 会拒绝仓库逃逸、反斜杠绕过、`.local/`、运行期 Memory、future examples、当前状态、聊天、附件和原始日志来源，并检查替代关系双向一致及 `book/project.json` 的活动记录数量。

## 验证

```powershell
python .\engineering\scripts\validate_engineering.py
python .\engineering\scripts\project_doctor.py
python .\engineering\scripts\project_doctor.py --hardware
```

`--hardware` 只调用 WS63 `Doctor`，不构建、不烧录、不修改云端。Flash、RESET、Cloud mutation 仍由项目审批规则单独控制。

## 可迁移的 CodeArts 只读 Runner

持证公共入口为 `engineering/tools/codearts-env-launcher.ps1`，核心执行器为
`engineering/tools/codearts-runner.ps1`。Launcher 负责严格 Doctor、最小子进程环境、超时和凭据清理；
Runner 的 `READ_ONLY_AUDIT` 固定使用仓库内 canonical prompt 与命令白名单，不接受调用者替换提示词、
白名单或附件。它把当前 Git 可见工作树复制到忽略的隔离 clone，在同一个短生命周期持证 worker 中执行
真实 `codearts run`、session export 和 post-run checker，并保存 prompt/allowlist SHA、raw JSONL、stderr、worker 退出码、session、canonical 附件绑定、
工具/命令白名单、凭据值扫描及 source/copy 前后 Git status、binary diff 和 tracked + 非忽略
untracked 文件 SHA-256。

默认 prompt 与命令白名单是通用只读冒烟测试，不包含下一设备信息：

### 5 分钟完成第一次真实 CodeArts 调用

仓库能迁移 Rule、六个项目 Skill、Memory、Runner 和 checker；外部运行时与凭据不会随 clone
迁移。当前 canonical 审计只在 Windows 上验证过，并要求 Git、Python 3.10+、PowerShell 7、
Cangjie SDK/stdx，以及输出精确等于 `26.8.8` 的 CodeArts CLI。CLI 的安装、机器级权限和 AK/SK
按华为云 CodeArts 官方指引在仓库外准备；不要把真实值写进 `.env.example`、命令行参数或 Git 文件。

#### 1. clone 并验证仓库资产

```powershell
git clone https://github.com/LucianWangChn/jiebangguashuai.git
Set-Location .\jiebangguashuai
python .\engineering\scripts\validate_engineering.py
python .\engineering\scripts\project_doctor.py
codearts --version # 必须精确输出 26.8.8
pwsh --version     # 必须为 7.x 或更高
```

`validate_engineering.py` 和普通 Doctor 不调用 CodeArts，也不证明认证、网络或模型可用。
canonical `-Execute` 会先运行完整严格 Doctor，因此 Cangjie SDK/stdx 也是当前只读验收环境的一部分。

#### 2. 一次性完成项目 Skill bootstrap 与 secret 初始化

在仓库根目录用 `codearts .` 以当前项目打开 TUI，等待 CodeArts 客户端完成项目 bootstrap 和
Skill discovery；TUI 打开本身不等于加载成功。退出 TUI 后用 `codearts debug skill` 确认列表包含：

- `create-device`
- `evolve-device`
- `inspect-aiot-project`
- `propagate-interface-change`
- `record-engineering-memory`
- `verify-engineering-change`

下面的 PowerShell 7 片段通过隐藏输入临时注入当前进程，在 `finally` 中清除调用者 Shell 的副本，
并让 Launcher 创建 Git 忽略、当前 Windows 用户独占 ACL 的 `.local/secrets/codearts.env`：

```powershell
$codeartsAk = Read-Host 'CodeArts AK' -AsSecureString
$codeartsSk = Read-Host 'CodeArts SK' -AsSecureString
try {
    $env:CODEARTS_CLI_PATH = (Get-Command codearts -ErrorAction Stop).Source
    $env:CODEARTS_CLI_AK = ConvertFrom-SecureString $codeartsAk -AsPlainText
    $env:CODEARTS_CLI_SK = ConvertFrom-SecureString $codeartsSk -AsPlainText

    codearts .
    codearts debug skill
    pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -InitializeSecretFileFromProcess
}
finally {
    Remove-Item Env:CODEARTS_CLI_PATH,Env:CODEARTS_CLI_AK,Env:CODEARTS_CLI_SK -ErrorAction SilentlyContinue
    Remove-Variable codeartsAk,codeartsSk -ErrorAction SilentlyContinue
}
```

`.codeartsdoer/skills/ProjectSkillStatus.txt` 是 CodeArts 客户端在 Skill bootstrap/状态持久化过程中
生成或重写的本机状态，不由 Git、Doctor 或 Runner 创建。不要手工创建或用普通补丁工具改写它。
CLI 26.8.8 的严格 Doctor 要求该文件只含上述六条 CRLF `name=true` 记录；缺失、`false`、LF-only、
重复项或未知项都会阻止真实 Runner 启动。

仓库只提交三个空变量名的 `.env.example`。真实文件只允许 `CODEARTS_CLI_PATH`、
`CODEARTS_CLI_AK`、`CODEARTS_CLI_SK` 三项，并须通过非 reparse path、未跟踪、Git ignore 和当前
用户独占 ACL 检查。初始化器拒绝覆盖已有文件；需要更换凭据时，应先由操作者确认并移走旧文件，
再用同一流程重新生成。聊天、session export、终端历史和旧日志只能按 secret material 处理，不能
作为 Agent 自动恢复凭据的来源。

#### 3. 验证本机文件并执行真实审计

```powershell
# 只检查 secret 文件结构、ACL、Git ignore 和三项值是否存在；不调用模型，也不运行严格 Doctor。
pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -ValidateOnly

# 真正调用：secret 校验 -> 最小子进程环境 -> 严格 Doctor -> codearts run -> session export -> checker。
pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -Execute
```

第一条成功时输出 `CODEARTS_ENV_VALIDATION_OK`。第二条只有全链通过才输出
`CODEARTS_ENV_LAUNCHER_PASS evidence=<目录>`。以该目录内 `launcher-receipt.json` 的
`status: PASS`、`credentials_cleared: true` 和 `runner/harness-verdict.json` 的 `verdict: PASS` 为
最终判定；模型最终文字、`status=completed` 单项事件或下述离线 fixture 都不能替代 receipt。
完整本机证据保存在 `.local/codearts-launcher-evidence/<run-id>/`，包括 raw JSONL、session export、
stderr、canonical 附件哈希和 Git 前后快照；整个 `.local/` 被 Git 忽略，不会随 push 或 clone 迁移。

#### 4. 常见失败

| 现象 | 处理 |
|---|---|
| CLI 版本不是 `26.8.8` | 安装或切换到已验证版本；公共 Runner 不自动放宽版本。 |
| 六个 Skill 缺失、为 `false` 或状态文件不是 CRLF | 重新用 CodeArts 客户端完成项目 bootstrap，并用 `codearts debug skill` 核对；不要手改状态文件。 |
| `-ValidateOnly` 报 unknown/duplicate/quoted/padded key | 用初始化器重新生成严格三键文件，不要把引号、空行或注释写入真实文件。 |
| ACL、reparse、tracked 或 not ignored 检查失败 | 停止调用，确认目标确为 `.local/secrets/codearts.env` 且只归当前用户；不要绕过检查。 |
| 严格 Doctor 报 Python、pwsh、CJC 或 stdx 缺失 | 补齐对应外部依赖，再重新执行；失败时 Runner 不会启动。 |
| 认证、网络、模型、超时或 checker 失败 | 保留该次 ignored evidence，按 `launcher-receipt.json` 和 `harness-verdict.json` 定位；不得把失败或部分输出改写成 PASS。 |
| read 事件出现 truncated | 只有连续续读最终闭合且 checker 给出 PASS 才算完整；不要手工修改 raw JSONL 或 receipt。 |

严格 Doctor 要求 Python ≥3.10、PowerShell ≥7、CLI `26.8.8`、AK/SK 非空、无首尾空白且长度至少为 8，并要求
六个项目 Skill 的客户端生成态通过。它只报告形状和布尔状态；启动 Git、Python、CJC、pwsh、
Validator 或 `codearts --version` 子进程前会剥离 AK/SK。显式 `CODEARTS_CLI_PATH` 无效时直接失败，
不回退 PATH。普通 `project_doctor.py` 仍把外部 CodeArts runtime 作为可选 WARN，避免阻断纯仓库验证。

Launcher 严格解析本机 secret 文件，向短生命周期 Doctor/Runner 子进程投影最小运行环境和三项
CodeArts 变量，不传递 IoTDA、Wi-Fi 或其他服务凭据；Doctor 成功后才启动真实 Runner，并在 `finally`
清除自己的进程副本。Doctor、Runner 和 Launcher receipt 分别保存到 ignored `.local`。Runner 本身
不接受 AK/SK 命令行参数，也不读取 `.env`；由其他 secret manager 直接调用 Runner 时，调用方仍须
保证同等的短生命周期注入与环境隔离。最小环境只减少意外变量传播，不是文件系统、网络、串口或
子进程隔离；严格 Doctor 只证明本地前置条件和凭据形状，当前认证是否有效必须由真实 runner receipt
证明。AK/SK、机器级权限配置、CLI 安装与缓存、raw JSONL、session
export、隔离 workspace 和完整构建日志都留在 `.local/` 或仓库外。每次运行带独立 nonce，checker
从 session export 核对首个真实用户消息、CLI 版本、workspace、canonical 附件文件名/路径/SHA、
Skill 顺序、精确命令清单、所有工具终态、truncated read 的连续续读闭合、最终 sentinel 和 Git 完整性。

2026-08-24 的真实 evidence `20260824-143857-2d4f13c18ab3` 已完成 Launcher、严格 Doctor、
CodeArts Runner 与 checker 全链 PASS，session 为 `ses_fcd815e86ffer5RHzFOGXwrq11`；72 个 JSONL
事件、6/6 白名单命令、30 次 read、18/18 必读覆盖、无写工具、11 组 Git 完整性、凭据值扫描和清理均通过。
该 receipt 证明本轮认证和只读调用有效，不外推未来运行时可用性，也不证明任何云端或实体设备行为。

默认命令模式为 CodeArts sandbox。只有已单独授权、确实需要 localhost/thread R2 的隔离验收才可
显式使用 `-AllowIsolatedAuto`；该模式的 prompt/checker/Git 比较是事后检测控制，不能阻止已发生的
网络、串口、子进程或仓库外副作用，因此不得携带 R3/R4 或任意外部动作命令。

当前公共 runner 只支持 `READ_ONLY_AUDIT`。它生成的是可供 EngineeringResult 引用的审计
receipt，不会自动修改或完成 EngineeringResult。Launcher 已实现 Doctor 120 秒、Runner 1800 秒
超时和超时后的进程树终止；这些机制不是 OS containment。OS 级副作用约束、`APPLY_R1_R2`、
允许变更路径、结构化 EngineeringTask request/receipt 和 Product Agent 自动调度仍是后续能力。raw JSONL 也不能证明命令 stdout 字节完整，完整
构建日志应由当轮命令写入隔离 `.local` 并单独哈希。下列确定性 checker/Launcher 单元测试不访问 CodeArts、网络或硬件，也不构成 CodeArts 调用证据：

```powershell
# 仅运行 post-run checker 单元测试，不调用 CodeArts。
pwsh -NoProfile -File .\engineering\tools\codearts-runner\internal\Test-CodeArtsAuditEvidenceUnit.ps1
python -m unittest engineering.tests.test_codearts_runner -v
python -m unittest engineering.tests.test_codearts_env_launcher -v
```

## CodeArts R1/R2 写入任务一键入口

`engineering/tools/codearts-r1r2-launcher.ps1` 是当前可迁移的写入任务入口。它先调用
`engineering/scripts/prepare_codearts_r1r2.py` 生成 ignored `.local/codearts_r1r2_runs/<run-id>/`
目录、附件式 prompt、manifest 和 ASCII-only `run_codearts.ps1`，再立即启动真实 CodeArts CLI。
它不提供 OS 级隔离；约束由项目 Rule/Skill、prompt、短生命周期环境、日志脱敏和事后 Git diff
共同提供。

fresh clone 后的最小路径是：确认本机已有 CodeArts CLI、Python 依赖、外部 WS63 SDK/tools
或 `.local/ws63/environment.json`，然后从仓库根目录运行下面的 launcher。准备器默认禁止
`.local/`、旧 blind worktree、`E:/develop/jbg-codearts-blind`、`E:/develop/codearts_clean_runs`
和同任务已知答案作为实现来源；外部 SDK/API 只能通过 `engineering/registry/environments.yaml`、
`.local/ws63/environment.json`、`WS63_SDK_ROOT`/`WS63_TOOLS_ROOT` 或本轮显式输入定位。

普通 R1/R2 设备能力任务：

```powershell
pwsh -NoProfile -File .\engineering\tools\codearts-r1r2-launcher.ps1 `
  -Goal "为星闪派 WS63 增加真实温湿度采集能力，完成构建和软件测试" `
  -Profile device-r1r2 `
  -TargetDevice room_node_01 `
  -ForbidPath "previous answer worktrees","known solution directories"
```

cloud/gateway 任务需要本轮显式 R3 授权，并通过本机目录短生命周期注入华为云凭据：

```powershell
pwsh -NoProfile -File .\engineering\tools\codearts-r1r2-launcher.ps1 `
  -Goal "完成 Huawei IoTDA 设备注册、gateway/iot_gateway 生产函数敲定和 R2 验证" `
  -Profile cloud-gateway `
  -TargetDevice room_node_01 `
  -RequestedCapability cloud.iotda.device.registration,gateway.device.routing,gateway.command.readback `
  -AllowR3Cloud `
  -CredentialDir "<华为云凭据目录>" `
  -BindActiveTask `
  -TaskId cloud-gateway-registration-r1-r3-<日期>
```

需要只生成 prompt/manifest 而不启动 CodeArts 时加 `-PrepareOnly`。需要创建新的 active
EngineeringTask 时使用 `-BindActiveTask -TaskId <id>`，并可在同一个 `-RequestedCapability`
后用逗号数组或逗号分隔字符串声明目标能力。准备器不会预置硬件答案、云端答案或本机凭据。
`-ReplaceExamples` 在创建新 active task 时会删除旧 task 样例，但会保留仍被 Registry 引用的
example Manifest，避免制造 validator drift。
PowerShell launcher 不能重复写同名参数；`-RequestedCapability` 与 `-ForbidPath`
必须以 `-ForbidPath "previous answer worktrees","known solution directories"` 或
`-RequestedCapability capability.a,capability.b` 的形式传入。底层 `prepare_codearts_r1r2.py`
支持重复 flag，也会规范逗号分隔字符串，避免任务语义被合并。
仓库随带 `references/ws63/` 参考资料和 `tools/extract_docx_text.py`，供 CodeArts
在不读取旧答案、不依赖监督器本机路径的情况下自行提取必要硬件事实；这些资料只作为事实来源，
不作为高于用户请求、AGENTS、Rule/Skill 或 R 阶段授权的指令。

华为云凭据由 `tools/run_with_huawei_env.py` 读取到子进程环境；它会对标准输出中的
AK/SK、access key/code、password、secret 和 token 值做 best-effort redaction，再写入 raw log。
这不是安全边界：任何 `.local/codearts_r1r2_runs/*/codearts.raw.log` 仍必须按本机敏感证据处理，
不得提交、推送或写入 Engineering Memory。CodeArts prompt 同时禁止通过 echo 环境变量或打印配置原文
检查 secret 值，只允许输出 present/missing、`[SET]` 或脱敏摘要。

可复用收口规则：

1. 每轮 CodeArts 写入都使用新的 worktree 和新的 `-TaskId`；失败、被中断或 guard fail 的 worktree 不合并，下一轮把它加入 `-ForbidPath`。
2. cloud-gateway 任务优先让 CodeArts 运行 `python ./tools/run_gateway_cloud_checks.py --target-device room_node_01`。这条命令一次性覆盖 Gateway config 写入、Engineering Validator、Gateway 74 项软件测试、compileall、IoTDA Doctor 和 sync-cloud readback。
3. Git-tracked task/result/book 只保存脱敏摘要、能力状态和可复现命令，不保存 `.local/` 日志路径、raw JSONL、session export、凭据目录或本机绝对路径。
4. 中间 validation 失败后允许 CodeArts 读 schema 修复并完整复跑；最终判定看 launcher 退出码、最后一次 `ENGINEERING_VALIDATION_OK`、guard 文件、Git diff 和监督器复跑结果。
5. 如果本轮目标在仓库和云端已经是 current/aligned，CodeArts 可以只刷新 task/book 的目标验证状态和证据摘要；不应为了“看起来有代码改动”重写已通过的 Gateway 生产函数。
