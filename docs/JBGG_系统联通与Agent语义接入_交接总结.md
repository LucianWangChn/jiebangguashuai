# 揭榜挂帅 AIoT 项目 —— 系统联通与 Agent 语义接入交接总结

> 生成时间：会话结束时刻（会话内时间线为 2026-09-03 19:00-20:00 UTC+8）
> 仓库：`<repo>`
> 用途：交接给新的 AI 会话，快速恢复上下文

---

## 一、系统拓扑（当前实际运行）

```
┌─────────────┐  星闪 SLE   ┌──────────────┐   WiFi/2.4G   ┌────────────┐
│ env 板 COM10 │ ─────────→ │ room 板 COM9  │ ───────────→ │  IoTDA 云   │
│ ENV_NODE     │  (T→G)     │ ROOM_NODE(G) │  MQTT 1883   │  (华为云)    │
│ AHT20 温湿度  │            │ SLE G server │              └─────┬──────┘
└─────────────┘            └──────────────┘                    │ 规则转发
                                                                 ↓
                        ┌─────────────────────────  PC (Windows) ──────────────┐
                        │  Gateway :8787 (python iot_gateway, control_owner=agent)│
                        │      ↑ 四接口                                            │
                        │  Product Agent :8790 (Cangjie agent.exe)                │
                        │      ↑ 四接口                                            │
                        │  DeepSeek 语义桥 :8795 (tools/semantic_bridge.py) ★新增  │
                        │      ↑                                                   │
                        │  CodeArts Agent (<CodeArts 安装目录> Agent, 码道) ★新增          │
                        └─────────────────────────┬───────────────────────────────┘
                                                  │ hdc rport tcp:8795 (USB↔平板)
                                                  ↓
                        ┌──────── 平板 R901 (OpenHarmony 6.1.0.31, API23) ───────┐
                        │  HAP com.xingshan.jiebangguashuai                      │
                        │  baseUrl = http://127.0.0.1:8795  ← 指向语义桥          │
                        │  页面：首页灯控 / 对话界面 / 环境状态页                  │
                        └────────────────────────────────────────────────────────┘
```

**关键链路**：平板 → 语义桥(8795) → DeepSeek 解析意图 → 转发 Product Agent(8790) → Gateway(8787) → IoTDA → room 板 → (SLE) env 板

---

## 二、本会话完成的任务清单

### 1. room 板固件修复（星闪 SLE 数据面）★核心
**问题**：env 帧经 SLE 到达 room 板后，room 主循环 1-2 秒内停摆（5/5 次启动复现）。

**根因**：
- SLE `write_request_cb` 运行在 SLE 协议栈/ISR 上下文，其中调用 `osal_mutex_unlock` 属非法操作（ISR 中不得用互斥锁）
- `osal_mutex_trylock` 返回 TRUE(1)/FALSE(0)，而代码拿它和 `OSAL_SUCCESS`(=0) 比较，判断完全相反（成功当失败）

**修复**（`hardware/ws63/firmware/connectivity/sle_gateway_server.c`）：
- 写回调改为**无锁单生产者有界环形队列**（volatile 计数器，ISR 安全）
- 新增 `sle_gateway_server_poll_nb()`（任务侧 trylock，改为 `!= 0` 判定成功）
- `app/smart_room.c`：env 数据消费移入独立任务 `env_bridge_task`（栈 0x4000，优先级 24）

**验证**：烧录 sha `fa55fd8b…` 后 120 秒串口日志：
- `ROOM_SLE_WRITE_ACCEPTED` 49 次 / `ROOM_SLE_WRITE_REJECTED` 0 次
- `ENV_DEVICE_JSON` 49 次（每帧都被消费）
- `IOTDA_PUBLISHED,type=3` 49 次（env 数据上云 rc:0）
- `ENV_BRIDGE_HEARTBEAT,queued=0` 持续、`APP_HEARTBEAT` 持续（无死锁）

### 2. Gateway 增加 env 设备路由
**问题**：Gateway 只有 room_node_01 单路由，env 数据被丢弃（累计 148 次 `no configured route for logical device 'env_node_01'`）。

**修复**：`.local/gateway/config.json` 从单 `device` 对象改为 `devices` 数组：
- room_node_01：primary、schema `0.1-rc1`、command_enabled、property_topic `sensor_data`
- env_node_01：**桥接路由**（`bridge_via_logical_device_id=room_node_01`）、schema `0.2-env-draft1`、只读、contract_topic `device_contract`（与 room 共享 envelope）

**验证**：Gateway 违规计数 148 → 0；`/v1/devices/env_node_01/state` 返回 ONLINE + 温湿度。

### 3. DeepSeek 语义桥（把"命令词表"升级为真 Agent）★核心
**背景**：原 Product Agent 是**白名单整句精确匹配**（只认"开灯""把灯打开"等原句），用户输入"有人时开灯"返回 `NEEDS_INPUT: outside the currently registered device capabilities`——用户评价"这不是真正的 agent"。

**方案**（零重编译，不碰 Cangjie/HAP 源码）：
- 新增 `tools/semantic_bridge.py`，监听 `:8795`
- 平板 baseUrl 指向 8795；桥收到 `/api/v1/requests` 先调 **DeepSeek API** 解析语义，再规范化为原 Agent 白名单可识别的动作转发
- 其余三接口（authorizations/tasks/snapshot）与 health 原样透传

**支持的意图**：
| 用户输入 | DeepSeek 意图 | 桥的处理 |
|---|---|---|
| 开灯 / 把灯关掉 | `set_light` | 转 "开灯"/"关灯" |
| 改成自动模式 | `set_control_mode` | 转 "切换到 AUTO 模式" |
| **有人时开灯 / 天黑了开灯 / 没人时关灯** | `set_control_mode` + rule_reason | 转 AUTO（房间板 AUTO 即本地规则引擎"有人且暗→开灯、无人→关灯"），detail 中带规则说明 |
| 屋里温度多少 / 现在状态 | `read_env` / `read_state` | 转查询 |
| 你好 / 谢谢 | `chat_reply` | 桥本地直接回 SUCCESS + 回复文本 |
| **我有一个新的空调板 帮我连接** | `codearts_dev` | 触发码道自动开发（见第 5 项） |

**凭据**：`.local/secrets/deepseek.env`（`DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL=https://api.deepseek.com` / `DEEPSEEK_MODEL=deepseek-v4-flash`），gitignored，不回显。原始 key 记录于 `.local/cred/MaasKey.txt`（旧 key 已失效，现用新 key）。

**注意**：deepseek-v4-flash 是**推理模型**，reasoning 会占用 max_tokens；桥里已把 `max_tokens` 设为 1200 并在 content 为空时重试。

**验证**：
- "有人时开灯" → PENDING_AUTHORIZATION → 授权后 `control_mode=AUTO`，且当时 motion=true & 暗 → **灯真实点亮**
- "屋里温度多少" → 返回 env_node_01 快照（33.1°C）
- "你好" → 桥返回中文问候

### 4. 平板 HAP 修复与重构建
**问题 A：环境页数据不自动刷新**
- 根因：`EnvView` 用 `ForEach(this.envMetrics, key: m.key)` 渲染，ArkUI 对稳定 key 的数组项复用组件、不随 @State 更新
- 修复（`harmony/entry/src/main/ets/pages/index.ets`）：
  - 环境页改为**静态 4 卡**（PIR/明暗/温度/湿度），值/色/图标全部直接读组件 @State（`envMetricValue/Label/Icon/Color/Syncing/Flash`）
  - 新增"最后更新 HH:mm:ss · 每 3 秒自动刷新"状态行（原先环境页没有任何时间戳）
  - 温湿度显示精度 1 位 → **2 位小数**（让变化可见）

**问题 B：文本请求 UNKNOWN 后输入框永久禁用**
- 根因：`handleTask` 的 `TASK_UNKNOWN` 分支只 pushMessage 后 return，没有任务重查；`textCmdState` 永停 UNKNOWN，而输入框 enabled 条件要求 `textCmdState !== 'UNKNOWN'`（灯/模式按钮有快照回读恢复逻辑，唯独文本请求漏了）
- 修复：UNKNOWN 分支也调用 `scheduleTaskRecovery(request_id, device_id)` 轮询到终态

**构建**：⚠️ hvigor 6.24.4 **拒绝含中文的工程路径**（报 000306003 Specification Limit Violation）。必须用 ASCII 副本构建：
- ASCII 构建副本：`<ASCII 构建副本>`（含签名配置）
- 流程：把仓库 `harmony/entry/src/main/ets/pages/index.ets` 复制到副本 → 在副本跑 `build.ps1`
- 产物：`entry\build\default\outputs\default\entry-default-signed.hap`
- 已归档：`.local/harmony-build/entry-default-signed-env-refresh.hap`（sha `7C388C71…`，含上述两项修复）

**安装**：USB file send 大文件会损坏（落 0 字节）→ 优先用 **TCP**：`hdc tmode port 8710` + `hdc tconn <平板 IP>:8710` + `file send` + `bm install -p`

### 5. 码道（CodeArts Agent）接入 —— 平板触发电脑开发
**目标**：平板输入"我现在有新的空调板 帮我连接" → 电脑自动打开码道 → 指令进对话框 → 用户按回车开始编码（录视频用）。

**已安装**：CodeArts Agent **中国站** 26.8.203（`<CodeArts 安装目录> Agent`，安装包 `codearts-agent-cn-x64-26.8.203.exe`）；用户已完成华为云中国站登录。
- ⚠️ 必须用中国站版本（国际站 `ap-southeast1` 的包无法用国内账号登录）

**新增** `tools/codearts_auto_dev.ps1`（**纯 ASCII，勿加中文注释**）：
1. 若码道未运行则启动；窗口标题为"欢迎"时用 `codearts-agent.cmd -r <WorkDir>` 打开仓库
2. `Force-Foreground`：最小化→恢复→SetForegroundWindow→BringWindowToTop→AppActivate（**必须真正置前**，否则后续按键无效）
3. `SendKeys("%u")` = Alt+U 打开码道对话面板（快捷键来自 vscode-codebot 的 `codebot.chat.Active`）
4. 点击输入框 **(1100, 800)**（缩放坐标系）聚焦
5. `Set-Clipboard` + `Ctrl+V` 粘贴指令
6. 截图存桌面 `codearts_auto_ready_*.png`
7. **不自动按 Enter** —— 留给用户手动发送（录视频需要看到"人工点发送"）

**语义桥联动**：`launch_codearts_demo()` 把 DeepSeek 提取的设备类型/任务描述拼成开发指令，写入 `.local/codearts-dev-prompt.txt`，调用该脚本（用 `powershell -File`）。

### 6. 平板中文输入法
平板已装 `com.openharmony.input.method`（中文输入法）但当前 IME 是 kikaInput（英文）。
```powershell
hdc -t <target> shell "ime -s com.openharmony.input.method"   # 切换到中文输入法
hdc -t <target> shell "ime -g"                                  # 查看当前 IME
```
键盘上点"英/中"键可切换中英文。实测拼音输入正常出候选词。

### 7. 平板截图存档（桌面）
- `jbg平板_主界面.jpeg`、`jbg平板_对话界面.jpeg`、`jbg平板_环境界面.jpeg`（1280×800）

---

## 三、常用操作命令（复制即用）

### 变量
```powershell
$hdc = "<DevEco 安装目录> Studio\sdk\default\openharmony\toolchains\hdc.exe"
$repo = "<repo>"
$t = Get-Content "$repo\.local\chain-tokens.json" -Raw | ConvertFrom-Json
```

### 连接平板（USB→TCP→rport）
```powershell
& $hdc kill; Start-Sleep 4
& $hdc list targets                                        # 等 USB 目标出现
& $hdc -t <平板 UDID> tmode port 8710 # 开 TCP 模式
& $hdc tconn <平板 IP>:8710                              # TCP 连接（可能需重试）
& $hdc -t <平板 IP>:8710 rport tcp:8795 tcp:8795         # 语义桥隧道（关键！）
& $hdc -t <平板 IP>:8710 rport tcp:8790 tcp:8790         # 原 Agent 隧道（可选）
& $hdc -t <平板 IP>:8710 fport ls                        # 确认隧道存在
```

### 带部署参数重启平板 HAP（参数丢失时必须）
```powershell
& $hdc -t <平板 IP>:8710 shell "aa force-stop com.xingshan.jiebangguashuai"
Start-Sleep 2
& $hdc -t <平板 IP>:8710 shell "aa start -a EntryAbility -b com.xingshan.jiebangguashuai --ps jbg.productAgent.baseUrl http://127.0.0.1:8795 --ps jbg.productAgent.apiToken $($t.agent_api_token) --ps jbg.productAgent.principal harmony-user --ps jbg.productAgent.lightingDeviceId room_node_01 --ps jbg.productAgent.environmentDeviceId env_node_01"
```

### 启动/重启本地服务
```powershell
# Gateway（:8787）
$env:PATH = "$repo\.local\venv\bin;" + $env:PATH
& "$repo\gateway\run.ps1" -Action Stop
& "$repo\gateway\run.ps1" -Action Serve -Background -CredentialDir "$repo\.local\cred" -ControlOwner agent -Port 8787

# Product Agent（:8790）
$env:JBG_AGENT_API_TOKEN = $t.agent_api_token
$env:GATEWAY_API_TOKEN = $t.gateway_api_token
$env:CANGJIE_STDX_PATH = "<CANGJIE_STDX_PATH>
& "$repo\agent\run.ps1" --serve 0.0.0.0 8790

# 语义桥（:8795）
Start-Process -FilePath "$repo\.local\venv\bin\python.exe" -ArgumentList "`"$repo\tools\semantic_bridge.py`"","--port","8795","--agent-base","http://127.0.0.1:8790" -WindowStyle Hidden
```

### 健康检查
```powershell
curl.exe -s http://127.0.0.1:8795/health                                     # 桥
curl.exe -s http://127.0.0.1:8790/health                                     # Agent
curl.exe -s -H "Authorization: Bearer $($t.gateway_api_token)" http://127.0.0.1:8787/v1/devices/env_node_01/state
```

### 模拟平板发指令（测试桥）
```powershell
$utf8 = New-Object System.Text.UTF8Encoding($false)
$body = '{"request_id":"t1","device_id":"room_node_01","principal":"harmony-user","text":"有人时开灯"}'
[System.IO.File]::WriteAllText("$env:TEMP\r.json", $body, $utf8)
curl.exe -s -X POST -H "Authorization: Bearer $($t.agent_api_token)" -H "Content-Type: application/json" --data-binary "@$env:TEMP\r.json" http://127.0.0.1:8795/api/v1/requests
```

### 硬件
- room 板 = **COM9**，env 板 = **COM10**，波特率 115200
- 烧录：`<BurnToolCmd.exe> --burn -n ws63 -m serial COM9 --baudRate 115200 -f <fwpkg>`（出现 "Please reset the device" 后需人工按 RESET）
- 测听：`& "$repo\hardware\ws63\workflow.ps1" -Action Monitor -Port COM9 -DurationSeconds 60 -NoPopup`

---

## 四、环境与坑（务必知道）

| 项目 | 说明 |
|---|---|
| 电脑 | Windows，屏幕物理 2560×1600 @150% 缩放（逻辑 1707×1067） |
| 平板 | R901，OpenHarmony 6.1.0.31，API 23，UDID `<平板 UDID>`，WiFi IP `<平板 IP>` |
| 热点 | REDMI K80（PC 与平板同网；**热点开了 AP 隔离时 PC↔平板互 ping 不通**，此时只能靠 USB + hdc rport） |
| Python | 用 `.local\venv\bin\python.exe`（有 paho/jsonschema）；MSYS/其他 python 缺 CA 证书 |
| ⚠️ hvigor 中文路径 | 含中文的路径一律报 `000306003 Specification Limit Violation` → 必须用 ASCII 副本 `<ASCII 构建副本>` 构建 HAP |
| ⚠️ PowerShell 5.1 编码 | `powershell -File` 用 **GBK** 读 .ps1；UTF-8 中文注释会乱码并**吞掉后续代码行**（曾导致 `$ix = 1100` 被注释吞掉）→ **.ps1 脚本必须纯 ASCII** |
| ⚠️ DPI 坐标 | 脚本内不要调 `SetProcessDPIAware()`，否则 GetWindowRect 返回物理像素、SetCursorPos 用逻辑像素，点击错位。统一用逻辑系（码道输入框 = 1100,800） |
| ⚠️ USB file send | 大文件（数百 KB）会静默落 0 字节 → 用 TCP（tmode port）传 |
| ⚠️ hdc 连接易断 | 平板休眠/重插 USB/force-stop 后目标消失 → `hdc kill` 后重连，并**重建 rport** |
| ⚠️ Gateway MQTT 会断 | 表现为 `mqtt_connected:false` + 设备 OFFLINE + HAP 快照 409 → 重启 Gateway 即可 |
| ⚠️ 板子重启后 | WiFi 重连期间上行会 `IOTDA_OUTBOUND_DROPPED`，等 `WIFI_CONNECTED`+`IOTDA_MQTT_CONNECTED` 后正常；必要时按 RESET |
| 密码/Token | 全部在 `.local/`（gitignored）：`.local/cred/`（IoTDA/IAM/设备）、`.local/chain-tokens.json`（agent/gateway token）、`.local/secrets/deepseek.env`（DeepSeek key）。**不要回显到聊天** |

---

## 五、当前状态与待办

**已联通**：env 板 →(星闪 SLE)→ room 板 → IoTDA → Gateway → Agent → 语义桥 → 平板（环境页实时刷新、对话可用中文、条件句可理解、码道可被触发）

**待办/可改进**：
1. 语义桥进程需手动启动（可做成开机自启/一键脚本 `start-semantic-bridge.ps1`）
2. 码道自动脚本的输入框坐标为硬编码 (1100,800)，若窗口大小/位置变化需重测
3. 语义桥目前无持久日志；排障可加请求日志
4. 平板 HAP 每次重启需重新注入部署参数（可用 `aa start` 脚本封装）
5. 本会话的代码改动尚未提交 git（room 固件、HAP index.ets、新增 tools 脚本）

**未提交的关键改动**：
- `hardware/ws63/firmware/connectivity/sle_gateway_server.c|h`（无锁队列 + poll_nb）
- `hardware/ws63/firmware/app/smart_room.c`（env_bridge_task）
- `hardware/ws63/config/device.json`（blinky 守卫）
- `hardware/ws63/internal/install-overlay.ps1`
- `harmony/entry/src/main/ets/pages/index.ets`（环境页刷新 + UNKNOWN 恢复）
- 新增 `tools/semantic_bridge.py`、`tools/codearts_auto_dev.ps1`
- 新增 `.local/gateway/config.json`（env 路由，gitignored）

---

## 六、演示脚本（录视频用）

1. 平板对话界面输入 **"我现在有新的空调板 帮我连接"** → 发送
2. 预期：平板显示"已收到：接入并开发新设备「空调板」…"；电脑上码道（CodeArts Agent）自动置前、Alt+U 打开对话面板、输入框出现完整开发指令
3. **人工按回车**（画面上看到"点发送"）→ 码道 AI 开始分析仓库、生成空调板接入开发计划
4. 可选：平板上再演示 环境页（温湿度实时刷新）、"有人时开灯"（授权后 AUTO 规则生效）

> 若链路异常，按顺序检查：① 三服务 8787/8790/8795 是否 LISTEN ② hdc targets + `fport ls` 是否有 8795 ③ Gateway `mqtt_connected` ④ 板子串口是否有 `IOTDA_PUBLISHED rc:0`
