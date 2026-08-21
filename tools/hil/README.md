# WS63 半自动烧录与串口验证工具

本目录保存可跨实验复用的硬件在环（HIL）工具。业务固件可以变化，但“烧录前检查—用户确认—下载前 RESET 提醒—烧录—烧录后 RESET 提醒—串口标志验证—证据归档”流程保持一致。

## 当前边界

- 适用芯片：WS63。
- 当前设备配置：`devices/A01.json`，润和星闪开发套件。
- 外设联调配置：`devices/A01-smart-light-smoke.json`，使用 `SMART_LIGHT_BOOT` 验证光随境动最小固件。
- `COM3` 已在 2026-08-21 识别为 `USB-SERIAL CH340K`（VID_1A86&PID_7522）；工具每次运行仍会检查端口是否存在、身份是否匹配且可打开。
- 当前未将 A01 写入 `book/model/physical-devices.yaml`：只有接板并完成实物检查后才能登记为实物事实。
- 工具不会自动选择其他 COM 口，也不会跳过用户确认。
- 第一版默认人工按 RESET，不假定 DTR/RTS 已连接复位电路。
- 工具不会编译或改写固件；它接收明确的 `.fwpkg`，便于复用于指导书中的任意实验。

## 依赖

- Windows PowerShell 7（Windows PowerShell 5.1 通常也可用）。
- `Get-CimInstance` 可读取 `Win32_SerialPort`。
- 华为/海思 `BurnToolCmd.exe`。
- SDK 配套的 CMake、Ninja、`ccache.exe` 和 `cc_riscv32_win_env`；构建包装器会校验路径，并在构建期间使用确定性的最小 `PATH`，避免误用其他 SDK 工具链。
- 已由 WS63 SDK 构建产生的 `.fwpkg`。
- 待验证固件应输出配置中的 `ready_marker`。当前 YOCC 基线固件使用 `YOCC_BOOT`；切换实验固件时必须同步修改标志。

## 推荐入口

新检出仓库应先按 [`../ws63/README.md`](../ws63/README.md) 生成本机环境配置，然后使用统一入口：

```powershell
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Doctor
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Build
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Preflight
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Flash
```

下文底层命令用于调试和复用。直接调用时必须显式传入本机路径，或设置对应的 `WS63_*` 环境变量；设备 JSON 不再保存开发者机器的 SDK/BurnTool 绝对路径。


## 从构建开始的一条命令

`Invoke-Ws63BuildFlashVerify.ps1` 复用同一确认与烧录流程，并在烧录前调用 SDK 的 `build.py`。它只构建当前 SDK 已选中的配置，不擅自切换 Kconfig 或复制实验源码：

```powershell
pwsh -File .\tools\hil\Invoke-Ws63BuildFlashVerify.ps1 `
  -SdkRoot C:\path\to\fbb_ws63\src `
  -Python C:\path\to\python.exe `
  -Ccache C:\path\to\ccache.exe `
  -Cmake C:\path\to\cmake.exe `
  -Ninja C:\path\to\ninja.exe `
  -ToolEnv C:\path\to\tool-runtime
```

仅构建、不触碰开发板：

```powershell
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Build
```

构建包装器要求产物时间戳来自本次构建，拒绝把旧 `.fwpkg` 当成本次产物。它还会在构建前删除当前目标中可再生的 `libsamples.a`，避免 SDK 增量归档残留上一实验的对象文件；这不会删除或改写 SDK 源码。设备配置可通过 `build_validation.required_patterns` 和 `forbidden_patterns` 对链接 map 做实验隔离校验。构建证据写入 `evidence/build/`。

例如 smart-light 配置要求 map 中存在 `smart_light_smoke.c.obj`，并拒绝仍含 `yocc_sensor_demo.c.obj` 的固件。这个校验必须在烧录确认前通过。

## 最安全的首次用法

先只做检查，不烧录：

```powershell
pwsh -File .\tools\hil\Invoke-Ws63FlashVerify.ps1 -PreflightOnly
```

若固件或端口不同，显式覆盖：

```powershell
pwsh -File .\tools\hil\Invoke-Ws63FlashVerify.ps1 `
  -PreflightOnly `
  -Port COM3 `
  -Firmware E:\path\to\ws63-liteos-app_all.fwpkg
```

真正烧录：

```powershell
pwsh -File .\tools\hil\Invoke-Ws63FlashVerify.ps1 `
  -Port COM3 `
  -Firmware E:\path\to\ws63-liteos-app_all.fwpkg
```

脚本显示设备、串口、固件大小和 SHA-256。只有输入**区分大小写的 `YES`**才调用烧录工具。随后有两次目的不同的人工复位：

1. BurnTool 启动前，根据弹窗提示准备按 RESET，使板卡进入下载流程。
2. BurnTool 明确返回成功后，脚本先打开串口，再弹出第二次提醒；此时按 RESET 使新固件启动，然后点击确定并等待启动标志。

第二次提醒不能省略：当前板卡烧录结束后不会可靠地自动进入应用，未复位时串口可能保持 0 字节。

脚本运行时可读取 `evidence/hil/latest-run.json` 判断当前阶段。`FLASHING` 表示 BurnTool 仍在运行，此时应查看该文件给出的 `flash_log`，不能因对话侧暂时没有新输出而判定脚本未启动或卡住。

自动化测试可用 `-ConfirmationToken` 验证取消分支，但不得在连接实物时将 `YES` 写进常用脚本。`-SkipSerialVerify` 仅用于诊断 BurnTool，不形成 E2 证据。

## 退出码和结果

| 退出码 | `result.json` 结果 | 含义 |
|---:|---|---|
| 0 | `PREFLIGHT_OK` | 仅检查成功，未烧录 |
| 0 | `FLASH_SUCCESS_AND_READY` | 烧录成功且观察到启动标志 |
| 0 | `FLASH_SUCCESS_SERIAL_SKIPPED` | 烧录成功但明确跳过串口验证，不构成完整验收 |
| 10 | `USER_CANCELLED` | 未输入精确的 `YES`，未调用烧录工具 |
| 20 | `PREFLIGHT_FAILED` | 工具、固件、端口或端口占用检查失败 |
| 30 | `FLASH_FAILED` | BurnToolCmd 返回失败 |
| 40 | `FLASH_SUCCESS_BUT_NO_READY` | 烧录成功，但超时前未观察到启动标志 |

## 证据

默认写入仓库根目录的 `evidence/hil/<时间>-<随机后缀>/`：

- `manifest.json`：板卡配置、当前串口身份、固件元数据和工具参数；
- `device-config.json`：本次使用的设备配置快照；
- `firmware.sha256`：固件哈希；
- `flash-command.txt`：实际烧录命令；
- `flash.log`：烧录工具输出；
- `serial.log`：烧录后的串口输出；
- `state.json`：本次运行的当前/最终阶段；
- `result.json`：机器可读的最终结果。

`evidence/hil/latest-run.json` 指向最近一次运行并同步其阶段，便于另一个终端或自动化代理在长时间烧录期间查询状态。

原始证据默认不提交 Git，避免日志膨胀和意外提交敏感运行信息。需要形成比赛证据时，应人工审查、脱敏后按项目证据规范归档。

## 新增设备或复用到其他实验

1. 复制 `devices/A01.json`，使用稳定设备编号命名。
2. 修改串口、波特率、BurnTool 路径、固件路径和启动标志。
3. 在接板实物检查前，将 `profile_status` 保持为非 VERIFIED 状态。
4. 运行 `-PreflightOnly`。
5. 首次烧录后核对 VID/PID、板卡贴纸、固件标志和实体行为，再更新实物台账。

业务固件无需复制本工具。指导书中的三色灯、PIR、光敏和 OLED 实验均可通过 `-Firmware` 或独立设备配置复用同一烧录流程。

## BurnTool 参数依据

WS63 使用官方说明中的形式：

```text
BurnToolCmd.exe --burn -n ws63 -m serial COM3 --baudRate 115200 -f firmware.fwpkg
```

旧提醒脚本使用了另一组位置参数；本工具已经改为 `readme_zh.txt` 明确记录的 WS63 `--baudRate` 形式。



## 自检

确认门测试不需要开发板，也不会运行真实 BurnTool：

```powershell
pwsh -File .\tests\Test-Ws63ConfirmationGate.ps1
```

该测试验证小写 `yes` 会被取消，退出码为 10，且不会生成 `flash-command.txt`。

## 实板验证状态

2026-08-21 已在 A01 的 `USB-SERIAL CH340K (COM3)` 上完成一次完整闭环：

- 使用固定的项目工具链环境执行 `build.py ws63-liteos-app -j1`；
- 构建日志包含 `Build target:ws63_liteos_app success` 和 `packet success!`；
- BurnTool 返回 0，并输出 `Burned successfully.`；
- 串口观察到 YOCC 基线固件标志 `YOCC_BOOT`；
- HIL 结果为 `FLASH_SUCCESS_AND_READY`。

本次固件仅用于验证构建、烧录和串口链路，不代表 PIR、光敏、三色灯或 OLED 比赛功能已经完成。启动日志曾出现 `Flash Init Fail! ret = 0x80001341`，之后系统仍进入调度器并启动 YOCC 示例；该信息作为待调查警告保留，后续切换正式实验固件时需要复核是否仍然出现。

## 自动复位可行性

匹配板卡的 `HIHOPE_NEARLINK_DK_3863E_V03.pdf` 第 2 页显示：RESET 按键 S1 将 `POWER_ON_C` 拉低；板载 CH340K 仅连接 TXD/RXD，DTR#、RTS# 和 CTS# 均未连接到 `POWER_ON_C`。指导手册也明确要求在 BurnTool 提示连接时人工复位。因此当前板卡不能仅靠 COM3 的 DTR/RTS 实现完全自动烧录。

可用下面的无烧录诊断再次核验控制线。它只切换 DTR/RTS 并监听重启标志，不调用 BurnTool：

```powershell
pwsh -File .\tools\hil\Test-Ws63ControlLineReset.ps1
```

退出码 0 表示至少一种脉冲触发了重启；退出码 60 表示未检测到控制线复位。证据写入 `evidence/hil-reset-probe/`。

2026-08-21 已在 A01 上实际执行上述诊断：DTR、RTS、DTR+RTS 三种脉冲均未触发重启，YOCC 数据序号连续，结果为 `NO_CONTROL_LINE_RESET_DETECTED`。这与原理图中控制线未连接的结论一致。

完全自动化有两条实施路径：

1. 增加独立 USB GPIO/继电器/开漏晶体管，将 `POWER_ON_C` 短时拉低；烧录脚本在启动 BurnTool 后控制该设备产生复位脉冲。
2. 对板卡做硬件改造，将可控信号通过合适的开漏或脉冲电路接入 `POWER_ON_C`。不建议把 DTR 直接硬连 RESET，以免串口打开时持续保持复位。

BurnTool 的通用配置包含 `resetBeforeBurn`，但官方 WS63 命令说明未承诺该选项能在应用运行态进入下载模式；在完成独立实验前，不能把它当作已支持的自动复位能力。无论采用哪种自动复位方式，固件身份展示和大写 `YES` 用户确认门都应保留。
