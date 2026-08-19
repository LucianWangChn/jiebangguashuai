# 16 Tool、Skill 与 CodeArts Adapter 契约

## 1. Tool 与 Skill

- **Tool**：边界明确、可调用、可观察的原子能力，例如读取串口、查询影子、构建、烧录和获取 Git Diff。
- **Skill**：完成一类专业任务所需的知识、流程、脚本、参考资料和验收规则；Skill 可以编排多个 Tool，但不能隐式扩大权限。

Tool 的成功必须由机器可判定输出和 verifier 定义。Skill 的完成必须由其任务目标与证据定义，不能只依据最后一次工具调用。

## 2. Tool Registry Schema

每个正式 Tool 必须注册以下字段：

```yaml
tool:
  name: build_ws63
  namespace: engineering
  version: "1.0"
  description: "构建指定 WS63 固件目标"
  input_schema: {}
  output_schema: {}
  risk: R1
  permission:
    scope: engineering.build
    confirmation: none
  timeout: PT15M
  idempotent: conditional
  recoverable: true
  side_effects: [filesystem_artifact]
  success_condition: "exit_code == 0 AND build marker present AND artifact exists"
  verifier: verifier.ws63_build
  error_types: [INVALID_INPUT, PRECONDITION_FAILED, TIMEOUT, TOOL_FAILURE, VERIFICATION_FAILED]
  provenance: {}
```

必填语义：

- `name/namespace`：稳定唯一标识；
- `input_schema/output_schema`：禁止自由文本替代结构化参数；
- `risk/permission`：与第 08 章一致，权限按范围和时效授予；
- `timeout`：所有外部调用必须有界；
- `idempotent`：`true/false/conditional`，conditional 必须写条件；
- `recoverable`：失败后是否可安全恢复；
- `success_condition/verifier`：业务成功的确定性判据；
- `error_types`：供 Failure Router 使用的稳定分类。

## 3. 命名空间

推荐命名：

```text
home.get_device_status
home.get_shadow
home.send_device_command
home.wait_property
engineering.build_ws63
engineering.flash_ws63
engineering.read_serial
engineering.wait_serial
workspace.git_status
workspace.git_diff
coding.codearts
```

产品 Agent 默认只能看到 `home.*` 和经授权的只读状态工具；开发 Harness 才可看到 `engineering.*`、`workspace.*`、`coding.*`。产品 Agent 如需工程演化，必须按第 15 章创建 `EngineeringTask` 并经用户授权后委托 Development Harness；同名 shell 命令不能绕过 Registry 或委托边界直接取得更高权限。

## 4. 调用结果封装

```yaml
tool_result:
  invocation_id: inv-...
  tool_ref: engineering.build_ws63@1.0
  started_at: "..."
  ended_at: "..."
  exit_code: 0
  transport_ok: true
  output_ref: "..."
  redacted_summary: "..."
  success_condition_met: true
  verifier_result_ref: "..."
  error:
    type: null
    retryable: false
  evidence_refs: []
```

`transport_ok`、`exit_code`、`success_condition_met` 和任务节点 `SUCCESS` 是四个不同概念。

## 5. 当前工程工具的注册边界

截至 2026-08-19，以下是可作为 Adapter 输入的工作区事实，不是永久硬编码路径：

| 候选 Tool | 当前事实 | 限制 |
|---|---|---|
| `engineering.build_ws63` | 构建脚本和历史成功证据存在 | 每次仍须绑定当前 revision、产物和日志 |
| `engineering.flash_ws63` | CLI 与历史成功日志存在 | R4 工程副作用；必须任务授权、指定 `physical_device_id`/端口/产物哈希并明确确认 |
| `engineering.read_serial` | COM15 上真实运行证据存在 | COM15 尚未绑定板号，端口会变化 |
| `engineering.wait_serial` | 脚本路径存在 | 仍需按 marker/timeout 做任务级验证 |
| `home.get_device_status` | IoTDA 查询实现可轻封装 | 结果可能来自软件设备，必须检查 Binding |
| `home.get_shadow` | IoTDA 影子查询实现可轻封装 | Shadow 不等于实体动作 |
| `home.send_device_command` | 已有命令入口 | `risk: dynamic`；按设备、命令、参数、时段、环境与可逆性解析为 R1/R2/R3，执行参数 allowlist、权限 scope 和回读，高风险动作必须明确确认 |
| `home.wait_online` | `TARGET` | 一次查询不能冒充等待 |
| `home.wait_property` | `TARGET` | 必须实现轮询、超时和 freshness |

路径、命令和状态以 `model/repository-map.yaml` 与当前探测为准。

## 6. CodeArts Adapter

CodeArts 是工程执行后端之一，不是最终裁判。目标调用链为：

```text
Main Agent / Development Harness
→ Context Bundle
→ CodeArts Adapter
→ codearts run --format json
→ Raw Result
→ 独立 Git Diff
→ Contract Check / Build / Test
→ 授权后 Flash
→ Serial / Link / IoTDA / Physical Verification
→ System Model 与 Evidence 更新
```

截至 2026-08-19，本机已确定性核验 CodeArts CLI 版本 `26.8.8`，且 `codearts run --help` 明确支持 `--format json`，所以上述命令入口不再是纯目标设计。一次隔离临时 Git 仓库中的无风险写入探测因当前认证前置条件未就绪而没有产生目标文件修改；CLI 在输出认证失败信息时仍返回退出码 0。故当前只能确认 CLI/参数发现，不能确认写入链、Diff、构建或 Adapter 闭环。细分事实以 `model/repository-map.yaml` 为准，认证只记录状态与凭据引用是否就绪，不记录任何凭据值。

## 7. Context Bundle

Adapter 输入应落成可审计 Bundle：

```text
TASK.md             目标、非目标、完成定义、允许写入范围
RULES.md            宪章、安全、公共契约和代码规范切片
SYSTEM_CONTEXT.md   相关 System Model、Binding、仓库与工具切片
ERROR.md            可选；原始失败、复现步骤和已有尝试
MANIFEST.yaml       Schema 版本、文件哈希、revision、权限和敏感信息声明
```

Bundle 必须最小化、可重现、无明文凭据。Adapter 只允许 CodeArts 修改 `allowed_write_scope`，并在运行前后捕获 revision、工作树状态和文件清单。

## 8. CodeArts 成功判定

必须正式区分：

```text
CodeArts exit_code == 0
≠ 文件确实按要求改变
≠ Git Diff 合法
≠ Build/Test 成功
≠ Flash 成功
≠ 实体功能完成
≠ Task Success
```

Adapter 在 CodeArts 返回后必须独立执行：

1. 解析并保存脱敏 raw result；
2. 检查实际 Git Diff，不相信自述的 modified files；
3. 拒绝越界写入、凭据、生成垃圾和无关大改；
4. 运行契约检查、构建和测试；
5. 需要实体动作时重新进入权限门；
6. 由 Verifier 判定任务成功并写证据；
7. 失败时交给 Failure Router，而非无限重复调用 CodeArts。

## 9. 安全与可恢复性

- 任意命令执行器不得直接暴露给产品 Agent；
- 烧录、真实云变更、删除、发布和公共接口修改必须使用专用 Tool；
- Tool 输出默认脱敏，环境变量、headers、secret store 不得进入日志；
- 非幂等 Tool 重试前必须查询当前状态或执行补偿；
- Flash 前冻结产物哈希和目标 `physical_device_id`，失败时保留可回滚固件；
- Adapter 的每个结论必须能追溯到 invocation、Diff、verifier 和 evidence。
