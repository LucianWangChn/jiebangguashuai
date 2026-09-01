# WS63 硬件模块

本模块实现 Gateway 之前的设备侧基础能力：PIR、光敏、RGB、OLED、本地 AUTO/REMOTE 运行时、Wi-Fi，以及 Huawei IoTDA MQTT 双向通信。设备业务语义以 `book/contracts/DEVICE_CONTRACT.md` 为唯一依据。

`v0.2.2` 已烧录到实板，并完成本地 AUTO/REMOTE、IoTDA MQTT 上报、命令响应和设备影子回读。OLED 驱动已就绪，画面仍需人工目视确认。

## 目录

```text
hardware/ws63/
├─ workflow.ps1       唯一操作入口
├─ firmware/          仓库权威固件源码
├─ config/            可提交的设备配置和运行配置模板
├─ internal/          配置、构建、烧录、监督实现
├─ tests/             无硬件回归测试
├─ README.md          固定操作说明
└─ NOTES.md           结果、限制和复盘
```

外部调用者不应依赖 `internal/` 中的脚本名称。

## 从新检出开始

仓库不分发厂商 SDK、工具链、BurnTool 或串口驱动。默认目录布局为：仓库、`fbb_ws63/` 和 `tools/` 位于同一工作区根目录。

PEAP 覆盖固定对应厂商 SDK commit `afe1b317c9299d48bcfde7cd2ca719e65aa5edfb`。新环境必须检出该版本；`Prepare` 会拒绝未知 SDK 基线，避免在不兼容版本上静默套补丁。

```powershell
# 1. 生成 .local/ws63/environment.json
pwsh -File .\hardware\ws63\workflow.ps1 -Action Init

# 2. 检查 SDK、工具链、BurnTool 和串口依赖
pwsh -File .\hardware\ws63\workflow.ps1 -Action Doctor

# 3. 从 Windows Wi-Fi profile 和仓库外的 IoTDA 设备记录导入真实配置
pwsh -File .\hardware\ws63\workflow.ps1 -Action Configure `
  -WifiProfile '<2.4GHz-profile>' `
  -IoTdaDeviceFile '<experiment4_devices.full.json>' `
  -IoTdaRole SMART_LIGHT

# 4. 同步 overlay、选择 profile、构建并检查 Memory 和链接隔离
pwsh -File .\hardware\ws63\workflow.ps1 -Action Build

# 5. 只检查 COM 口、固件时间戳、大小和 SHA-256
pwsh -File .\hardware\ws63\workflow.ps1 -Action Preflight

# 6. 经本轮精确大写 YES 确认后才烧录
pwsh -File .\hardware\ws63\workflow.ps1 -Action Flash
```

`Configure` 不回显 Wi-Fi 密码和设备 secret。真实配置、生成证据和日志只进入 `.local/ws63/`；SDK overlay 中会产生含凭据的本地头文件，也不得提交或分享。

`runtime.json` 默认使用 `wifi.eap_method: "AUTO"`。学校 `BIT-Mobile` 需显式改为 `"PEAP"` 并在同一对象中提供 `identity`；`Prepare` 会校验并安装固定来源的 PEAP/MSCHAPv2 SDK 覆盖。该覆盖不包含身份或密码，认证是否通过仍须以实板日志验收。

其他动作：

| Action | 作用 |
|---|---|
| `Prepare` | 只同步固件、生成本地头文件并选择 SDK profile |
| `BuildFlash` | Prepare → Build → Flash，仍要求本轮 `YES` |
| `Watch` | 显示烧录阶段并持续跟踪 `flash.log` |
| `Monitor` | 实时记录串口；命中网络/MQTT 失败标志立即退出并保存证据；`-PromptReset` 在串口就绪后发出声音和弹窗提醒 |
| `VerifyCloud` | 只读验证 IoTDA 管理 API 与设备影子；显式加 `-RunCloudCommands` 才执行下行闭环 |

串口验收可直接执行：

```powershell
pwsh -File .\hardware\ws63\workflow.ps1 -Action Monitor -DurationSeconds 120

# 需要采集完整启动链时，串口就绪后再提醒人工 RESET
pwsh -File .\hardware\ws63\workflow.ps1 -Action Monitor `
  -DurationSeconds 120 -PromptReset
```

日志持续写入 `.local/ws63/evidence/serial/`。监督程序可以在监听进程运行时每隔数秒增量读取
`serial.log` 或 `state.json`，不需要等整个监听窗口结束后才判断。使用 `-StopOnSuccess` 时，命中
`IOTDA_MQTT_CONNECTED` 或 `IOTDA_PUBLISHED` 也会立即结束。

云端只读验收和命令闭环：

```powershell
# 默认不下发命令
pwsh -File .\hardware\ws63\workflow.ps1 -Action VerifyCloud `
  -CloudCredentialDir '<Huawei-cloud-credential-directory>'

# 另开 Monitor 后再显式执行：AUTO 冲突 → REMOTE → ON/OFF → 恢复 AUTO
pwsh -File .\hardware\ws63\workflow.ps1 -Action VerifyCloud `
  -CloudCredentialDir '<Huawei-cloud-credential-directory>' -RunCloudCommands
```

该动作读取仓库外的 IAM、项目和 Instance-Id 文件，不回显凭据；结果写入 `.local/ws63/evidence/cloud/`。

## Windows PowerShell 兼容边界

- 仓库内 JSON 和结构化文本统一按 UTF-8 显式读取；不能依赖 Windows PowerShell 5 对无 BOM 文件的本地代码页默认值。
- WS63 SDK 会把正常构建进度写入 stderr。`powershell.exe` 5.1 可能把这些行包装成 `ErrorRecord`，构建脚本因此保持它们为非终止输出，并以原生 `$LASTEXITCODE` 判断成功或失败。
- `tests/utf8-json-input.ps1` 同时在 Windows PowerShell 5.1、PowerShell 7 和复制后的真实 Build workflow 形状上守卫上述语义。

## 硬件接口

接口来自润和星闪套件课程实验：

| 外设 | WS63 | 当前语义 |
|---|---|---|
| PIR | GPIO12 / ADC5 | 高电平为 `motion_detected=true` |
| 光敏 | GPIO9 / ADC2 | 高电平为 `is_bright=true` |
| RED | GPIO7 / ADC0 | 高电平点亮 |
| GREEN | GPIO11 / ADC4 | 高电平点亮 |
| BLUE | GPIO10 / ADC3 | 高电平点亮 |
| OLED SCL | GPIO15 | I2C1，pin mode 2 |
| OLED SDA | GPIO16 | I2C1，pin mode 2 |

启动时 RGB 依次显示红、绿、蓝、白、灭。OLED 显示模式、PIR、明暗、灯、Wi-Fi、MQTT 和 `seq`。

## 设备运行时

- 输入每 50 ms 采样，连续 3 次一致后接受变化。
- AUTO：仅 `motion_detected && !is_bright` 时灯为 ON。
- REMOTE：传感器继续上报，本地规则不改变灯，允许 `set_light`。
- AUTO 下 `set_light` 返回 `FAILED / MODE_CONFLICT`。
- 每次启动生成 `boot_id`；所有 state、event、command_result 共用单调 `seq`。
- 状态变化立即上报，并每 5 秒周期上报。
- `request_id` 支持相同请求回放和不同内容冲突检测。
- 网络运行在独立任务中，断网重连不阻塞本地 AUTO 闭环。

## IoTDA Adapter

当前云端 `smarthome` 服务只映射已有物模型字段：

| 方向 | IoTDA 通道 | 内容 |
|---|---|---|
| 上行 | properties/report | `power`、`presence`；其中 `presence` 仅适配 PIR 当前触发值 |
| 上行 | messages/up | 完整 Device Contract state/event/command_result，位于 `content` |
| 下行 | commands | `set_light`、兼容别名 `switch_control`、`set_control_mode` |
| 下行 | messages/down | 完整 Device Contract command |
| 回读 | commands/response | IoTDA 系统命令响应 |

`presence` 不得在 Agent 层解释为持续占用；Agent/Gateway 应读取 messages/up 中的 `motion_detected`。Gateway 和 Agent 不属于本模块。

现行 IoTDA `smarthome` 服务已与 Device Contract 对齐：`set_light { power: "ON" | "OFF" }`、`set_control_mode { mode: "AUTO" | "REMOTE" }`，Gateway 使用 v5 标准命令并通过设备 ACK 与影子回读确认结果。设备影子偶尔仍会返回历史缓存的 `brightness`，该键已不属于现行物模型，也不参与控制。

## 网络传输与凭据边界

- WS63 设备侧固定使用 `tcp://<hostname>:1883`。这是课程 2-1/2-2 与厂商 WS63 示例验证过的兼容路径。
- 2-2 中的 `8883` 是 Python 应用侧数据转发 MQTTS 通道，不使用设备 ID/secret，不能直接套到本模块。
- 设备 secret 只存在于 `.local/ws63/runtime.json` 和生成的本地头文件，不写入日志或版本库。
- IoTDA 动态密码按参考凭据验证的 Huawei 算法生成：timestamp 作为 HMAC key，device secret 作为 message；NTP 每 6 小时同步一次。
- MQTT 1883 不提供链路加密，设备 ID 和动态鉴权值会以明文传输。该路径用于本阶段实板兼容验收，生产部署应单独完成板端 MQTTS 适配或由安全 Gateway 承载外网连接。

## 烧录安全

- 每次烧录都必须展示固件身份并取得新的精确大写 `YES`；授权云端操作不等于授权烧录。
- 板卡 DTR/RTS 不连接复位网，烧录前和烧录后都要人工按一次 RESET。
- BurnTool 输出可能被命令通道缓冲，以 `Watch`、阶段文件和 `flash.log` 为准。
- `Burned successfully` 只证明下载完成；复位后看到 `SMART_ROOM_BOOT` 才达到启动验收。
- 构建会删除可再生的旧 `libsamples.a`，并通过 map 同时检查必要对象存在、旧样例对象不存在。

## 验证

```powershell
pwsh -File .\hardware\ws63\tests\run.ps1
```

软件测试不能替代 PIR/光敏四状态、OLED、Wi-Fi、MQTT、命令和灯具实体行为验收。当前证据和下一验收门见 [NOTES.md](NOTES.md)。
