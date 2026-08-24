# 仓库协作与工程 Harness 规则

1. 开始任务前阅读根 `README.md`、`book/AGENTS.md`、`book/CURRENT_STATE.md`、`book/project.json`、`book/ROADMAP.md`、`engineering/README.md` 和目标模块 README；设备任务还要读取目标 Device Manifest、Capability Registry 与 Interface Catalog。`book/ROADMAP.md` 是 E0-E5 证据等级的权威定义。
2. 只按 `engineering/registry/devices/` 中的活动 Manifest 分类：目标不存在为 `CREATE_DEVICE`，存在为 `EVOLVE_DEVICE`。示例草案、`ABSENT` Capability 或候选 provider 不能证明设备存在。
3. 规划前记录 Git branch、commit、dirty paths 与任务范围交集并保护已有修改。受影响 Registry 或状态文档必须与现行源码核验为 `MATCH/DRIFT/UNKNOWN`；阻塞性漂移解决前不得进入 APPLY，历史 baseline 不要求等于后续 HEAD。
4. `PLAN_ONLY` 只允许产出 Classification、Baseline、Source Consistency、Context、Gap、Manifest draft、Topology/Cloud decision、Impact、Plan 和 Acceptance Matrix。不得借 dry-run 修改业务源码、云模型、外部 SDK、设备固件或实体状态，也不得把矩阵标为 PASS/FAIL。
5. 事实冲突时以新鲜实测证据和现行代码为先，其次是 `book/CURRENT_STATE.md`、`book/project.json` 与目标模块文档；无法确认的值保持 null `UNKNOWN`，不得按示例或经验补写关键标识。
6. `asset_id` 表示物理资产，`logical_device_id` 表示契约中的逻辑设备，IoTDA 设备 ID 是云映射。关键身份、固件、契约和云字段必须带事实状态；草案逻辑 ID 可以已分配但 `binding_status` 仍为 `UNBOUND`。
7. `ABSENT` Capability 的 provider 必须为 null；其 `VERIFIED/ABSENCE` 只证明仓库当前不具备该能力，不能证明候选设备已经存在。
8. 厂商 SDK、工具链、BurnTool、DevEco 与凭据保持仓库外部；仓库只声明发现方式、版本约束和验证方法，不复制外部 SDK。
9. 新节点必须显式选择 `DIRECT_IOTDA`、`SLE_BRIDGE` 或本地拓扑。SLE 必须记录不同 T/G 节点、各自的 CREATE/EVOLVE/UNCHANGED 分类和 T 到 G 链路。
10. 云表示与物理拓扑分开记录。IoTDA exact model 是产品级替换；复用产品前必须列出产品服务、全部受影响设备、模型差异和兼容性证据。
11. 多设备任务必须规划状态、事件、命令、故障和云映射隔离；SLE 还必须覆盖桥接归属与链路故障隔离。
12. 风险按 `R0_READ_ONLY`、`R1_REPO_EDIT`、`R2_BUILD_TEST`、`R3_CLOUD_MUTATION`、`R4_FLASH_OR_PHYSICAL` 分级。云端写操作和每次烧录都需要本轮单独授权；旧授权不可复用。
13. Build、Flash、正确启动、云端链路、实体行为和完整 E2E 是独立证据门。不得用低等级证据冒充更高等级结论。
14. Device Contract、IoTDA 模型、Gateway API、Agent Adapter 或 Harmony 传输任一接口变化，都要执行跨层传播分析，并同步 Schema、Registry、测试和文档。
15. 确定性检查下沉到 `engineering/scripts/`。修改 Harness、Rule、Skill、Registry、模板或 dry-run 后，运行 `python engineering/scripts/validate_engineering.py`。
16. 可复用工程经验放入 `.codeartsdoer/skills/`；Skill 只保留会改变决策的非显然经验，不重复通用编程常识，不创建无用途的 README、UI 元数据或空目录。
17. 本机绝对路径、原始日志、密码、Secret、Token、Cookie、账号资料和临时产物只能进入被忽略的 `.local/` 或外部环境，不得提交或写入 Registry。
18. 保持模块唯一公共入口和既有模板风格；保留其他人的并行改动，不重写已通过的 Schema、Registry 或验证脚本。
19. 只有新证据成立后才把能力从 `ABSENT/TARGET/PARTIAL/UNKNOWN` 提升为 `CURRENT/VERIFIED`，并同步 `engineering/`、`book/CURRENT_STATE.md` 与 `book/project.json`。
20. 在用户提交具体设备或能力目标前，不得预置下一任务的设备名、能力、硬件、候选接口、拓扑或云映射，也不得保存针对未来目标的 task/manifest/result fixture。`book/project.json.active_task` 为 null 时，`engineering/examples/` 下不得存在任何具体任务文件；通用性只用模板和确定性的内存语义单元测试证明。
21. `engineering/memory/records.yaml` 可隔离保存已脱敏、范围明确但根因尚待验证的 `CANDIDATE`，但只在具体任务和当前事实已知后检索匹配的 `ACTIVE`。记忆低于新鲜实测、现行源码、活动 Manifest、Registry 和当前状态文档，不能填充 UNKNOWN、提升能力或授予权限。
22. 非显然问题使用 `record-engineering-memory` Skill 去重和沉淀。每项证据必须绑定仓库内文件、精确 locator、校验时间和提交或 WORKTREE 内容哈希；E2+ 另绑定脱敏 evidence ID 或固件哈希。聊天、附件、原始日志、`engineering/examples/`、运行期 Agent Memory、当前状态文件、普通常识和无边界猜测不得作为工程记忆证据。
23. 只有根因成立且至少有通过或已观察的 E1+ 证据时才能晋升 `ACTIVE`。失效、推翻和替代必须显式标为 `STALE/INVALIDATED/SUPERSEDED`；替代关系必须双向一致，历史记录不得静默覆盖。
24. headless CodeArts 只读验收优先使用 `engineering/tools/codearts-env-launcher.ps1`：它从 ignored `.local/secrets/codearts.env` 严格读取且只读取三项 `CODEARTS_CLI_*`，校验当前用户独占 ACL/Git ignore，先跑严格 Doctor，再以显式最小子进程环境调用固定 canonical prompt/allowlist 的 `engineering/tools/codearts-runner.ps1`，并在 `finally` 清除 Launcher 与受控子进程副本。不得从聊天、session export、终端历史或旧日志恢复凭据，也不得向 CodeArts 子进程透传 IoTDA、Wi-Fi 或其他服务凭据；调用者长期 Shell 中的值必须由调用者另行清除。raw JSONL、stderr、session export 和隔离 workspace 只进入 ignored `.local/`。
25. CodeArts 提示词和 post-run checker 不是操作系统级执行权限边界。通用审计默认使用 sandbox；isolated auto 只能作为显式 R2 例外且不得携带 R3/R4 或任意外部副作用命令。每轮必须用唯一 nonce/session 绑定精确任务和 canonical 附件，并独立检查 Skill/工具/命令/read path 白名单、全部终态、CLI/worker 退出、session export、最终 sentinel 和 Git before/after；`status=completed` 且 `metadata.truncated=true` 的 read 不构成完整读取。
26. 除非当前写入引擎已有单独验证的事务回滚证据，否则 APPLY 按非事务处理并保持单写者。出现 stale-read、未知 dirty 变化或中断时先冻结 `git status --porcelain=v1 -uall`、binary diff、tracked + 非忽略 untracked tree/hash，再决定重放或修正；不得假设自动回滚，也不得把监督器修正归因给原 CodeArts 会话。
27. EngineeringResult `files_changed` 必须与任务范围内展开后的 Git 可见路径集合精确相等。默认短 status 会折叠 untracked 目录，`git diff` 不包含 untracked，二者都不能单独作为完整清单；活动 Result 使用 VERIFIED clean baseline 且 baseline commit 仍等于当前 HEAD 时，Validator 必须执行 expanded worktree 集合等值门。
28. 搜索工具启动失败、权限错误、无效正则或 PowerShell 非终止错误不等于零匹配。已知路径优先 exact read；否则使用成功退出且无错误流的 `Get-ChildItem`、`Select-String -SimpleMatch` 或显式转义 regex。确定性 fallback 成功前保持存在性 `UNKNOWN`，不得据此分类 `CREATE_DEVICE` 或宣称接口缺失。
