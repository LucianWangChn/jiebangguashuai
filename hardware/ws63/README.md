# WS63 硬件模块

本模块包含当前比赛唯一已迁入仓库的硬件能力：PIR 与光敏输入控制 RGB LED。对外只有一个入口：`workflow.ps1`。

## 目录

```text
hardware/ws63/
├─ workflow.ps1       统一入口
├─ firmware/          仓库权威固件源码
├─ config/            设备配置与环境模板
├─ internal/          构建、烧录、验证内部实现
├─ tests/             无硬件回归测试
├─ README.md          使用说明
└─ NOTES.md           实测结论与问题复盘
```

外部调用者不应直接依赖 `internal/` 中的文件名。

## 外部依赖

仓库不分发厂商 SDK、编译器、BurnTool 和 CH340 驱动。首次使用时应准备：

- WS63 SDK；
- SDK 配套 Python、CMake、Ninja、ccache 和 RISC-V 工具链；
- `BurnToolCmd.exe`；
- 可识别开发板的 USB 串口驱动。

默认假设仓库、`fbb_ws63/` 和 `tools/` 位于同一工作区根目录。其他布局可编辑生成的 `.local/ws63/environment.json`。

## 从新检出开始

```powershell
# 生成本机配置
pwsh -File .\hardware\ws63\workflow.ps1 -Action Init

# 检查全部外部依赖
pwsh -File .\hardware\ws63\workflow.ps1 -Action Doctor

# 同步固件、选择 profile、构建、检查 Memory 和链接隔离
pwsh -File .\hardware\ws63\workflow.ps1 -Action Build

# 只检查 COM 口、固件大小和 SHA-256
pwsh -File .\hardware\ws63\workflow.ps1 -Action Preflight

# 经精确大写 YES 确认后烧录并验证启动标志
pwsh -File .\hardware\ws63\workflow.ps1 -Action Flash
```

其他动作：

| Action | 作用 |
|---|---|
| `Prepare` | 只同步固件并选择 SDK profile |
| `BuildFlash` | Prepare → Build → Flash，仍保留 `YES` 确认 |
| `Watch` | 显示当前烧录阶段并跟踪 `flash.log` |

本机配置和原始证据统一放在 `.local/ws63/`，不会提交 Git。

## 硬件接口

接口来自润和星闪套件“光随境动”实验材料：

| 信号 | WS63 | 当前语义 |
|---|---|---|
| PIR | GPIO12 / ADC5 | 高电平暂按检测到人体，待完整实测 |
| 光敏 | GPIO9 / ADC2 | 高电平表示明亮 |
| RED | GPIO7 / ADC0 | 高电平点亮 |
| GREEN | GPIO11 / ADC4 | 高电平点亮 |
| BLUE | GPIO10 / ADC3 | 高电平点亮 |

固件启动时依次点亮红、绿、蓝，并输出：

```text
SMART_LIGHT_BOOT,v0.1.0,...
SMART_LIGHT_STATE,pir=<0|1>,bright=<0|1>,light_on=<0|1>
```

只有 `pir=1 && bright=0` 时三路 LED 同时点亮。输入连续三次一致后才接受变化。

## 烧录安全

- 固件身份展示后必须由用户输入精确大写 `YES`，不得固化确认令牌。
- 当前板卡不能通过 DTR/RTS 自动复位。
- 下载前按一次 RESET，使板卡进入下载流程。
- BurnTool 成功后，脚本先打开串口，再提醒第二次 RESET，使新应用启动。
- `Burned successfully` 只证明下载完成；必须看到 `SMART_LIGHT_BOOT` 才达到 E2。

## 构建防护

SDK 增量归档曾把旧 YOCC 对象保留在新固件中。当前流程会：

1. 只删除可再生的 `libsamples.a`；
2. 按当前配置重新归档；
3. 要求链接 map 包含 `smart_light_smoke.c.obj`；
4. 拒绝包含 `yocc_sensor_demo.c.obj` 的固件；
5. 保存 SHA-256、构建日志和 `memory-report.txt`。

## 测试

```powershell
pwsh -File .\hardware\ws63\tests\run.ps1
```

测试覆盖确认门、串口 PNP 回退、旧对象污染拒绝、PowerShell/JSON 解析和机器路径泄漏。软件测试不能替代实板 E2/E4/E5 证据。

当前实测范围与已知问题见 [NOTES.md](NOTES.md)。
