# WS63 可复用开发工作流

本目录把比赛中的 WS63 固件同步、配置选择、构建、隔离校验、烧录和串口验证固化为仓库能力。仓库包含业务源码和编排脚本；厂商 SDK、编译器、BurnTool 和 CH340 驱动受体积或授权限制，必须在本机另行安装。

## 从新检出开始

建议把 `jiebangguashuai/`、`fbb_ws63/` 和 `tools/` 放在同一工作区根目录。若目录布局不同，可手工编辑生成的本机配置。

```powershell
# 1. 生成仅本机使用、已被 Git 忽略的路径配置
pwsh -File .\tools\ws63\Initialize-Ws63Environment.ps1

# 2. 检查 SDK、构建工具和 BurnTool
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Doctor

# 3. 同步仓库固件到 SDK，并选择 smart-light profile
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Prepare

# 4. 构建并执行链接隔离校验，不操作开发板
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Build

# 5. 只检查 COM 口和固件身份
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Preflight

# 6. 经大写 YES 确认后烧录并验证串口
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Flash
```

`BuildFlash` 会依次执行 Prepare、Build、Flash，但仍保留烧录前的精确 `YES` 确认门。自动化代理不得把 `YES` 固化到常用脚本中。

## 本机配置

提交的是 `environment.example.json`，实际使用的是被忽略的 `environment.local.json`。配置只保存工具路径，不保存令牌、Cookie 或账号口令。也可以直接向底层脚本传参数，或设置 `WS63_SDK_ROOT`、`WS63_PYTHON`、`WS63_CCACHE`、`WS63_CMAKE`、`WS63_NINJA`、`WS63_TOOL_ENV`、`WS63_BURN_TOOL`。

设备配置位于 `tools/hil/devices/`，只保存板卡事实、串口、启动标志和 SDK 相对产物路径，不保存开发者机器的绝对路径。

## 必须理解的两个 RESET

1. **下载前 RESET**：BurnTool 开始等待设备时按下，使 WS63 进入下载流程。
2. **烧录后 RESET**：BurnTool 返回成功后，脚本先打开 COM3，再弹窗提醒复位，使新应用真正启动并让监听器捕获启动日志。

当前润和套件的 CH340K 只连接 TX/RX，DTR/RTS 未连接 `POWER_ON_C`，因此不能依靠串口控制线自动复位。两次人工动作不能合并，也不能因为显示 `Burned successfully` 就跳过第二次复位。

## 长任务监督

对话工具可能直到命令结束才返回 BurnTool 输出。运行中应读取：

```powershell
pwsh -File .\tools\hil\Watch-Ws63Run.ps1
```

阶段语义：

| 阶段 | 含义 |
|---|---|
| `PREFLIGHT_CHECK` | 检查设备、端口和固件 |
| `WAITING_FOR_DOWNLOAD_RESET` | 等待下载前复位提醒确认 |
| `FLASHING` | BurnTool 正在运行，应查看 `flash.log` |
| `FLASH_SUCCEEDED` | 下载成功，尚未证明应用启动 |
| `SERIAL_VERIFYING` | COM 口已准备，等待烧录后复位和启动标志 |
| `FINISHED` | 查看 `result.json` 获取最终结论 |

每次运行目录内的 `state.json` 是权威状态；`latest-run.json` 只是便利指针，短暂被占用时脚本会警告但不会让主流程失败。

构建证据还包含 `memory-report.txt`。包装器会自动发现 SDK 自带的 `riscv32-linux-musl-size.exe` 并只在本次构建的临时 PATH 中使用，避免代码尺寸统计因机器 PATH 不完整而失效。

## 防止旧实验混入

WS63 SDK 的增量静态归档可能保留前一个 profile 的对象成员。实测曾出现 Kconfig 和 `build.ninja` 已关闭 YOCC，但 `libsamples.a` 仍同时含 `yocc_sensor_demo.c.obj` 与 `smart_light_smoke.c.obj`。

构建包装器每次只删除可再生的 `libsamples.a`，强制 Ninja 按当前图重建；随后用设备配置中的 `build_validation` 检查链接 map。smart-light 包必须包含 `smart_light_smoke.c.obj`，并禁止 `yocc_sensor_demo.c.obj`。校验失败时不得进入烧录确认。

## 验证

无硬件回归测试：

```powershell
pwsh -File .\tests\Invoke-Ws63Tests.ps1
```

测试覆盖精确确认门、串口 PNP 回退、链接污染拒绝、PowerShell/JSON 语法和机器路径泄漏。实板验证仍需执行 Build → Preflight → Flash，并核对实体动作；软件测试不能替代 E2/E4/E5 证据。

完整烧录实现与证据格式见 [`../hil/README.md`](../hil/README.md)，本轮问题复盘见 [`RETROSPECTIVE.md`](RETROSPECTIVE.md)。
