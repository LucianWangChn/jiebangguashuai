# 决赛真机演示：从零启动与固定流程

> 本手册对应 `finals/integration` 的真实链路，不使用 Mock Gateway。现场入口是
> `demo/start_finals_real.ps1`，停止入口是 `demo/stop_finals_real.ps1`。
>
> 固定演示边界：运行闭环 + 记忆回家场景 + CodeArts CLI PLAN_ONLY。现场不做 coding、云端写入、编译、烧录。

## 0. 演示链路

```text
OpenHarmony 平板
  ├─ 麦克风 PCM → hdc rport 8796 → voice.finals_relay
  │                              ├─ 本地 sherpa-onnx KWS
  │                              ├─ 唤醒后先 RTTS：我在。
  │                              └─ 再打开 Huawei SIS 流式 ASR
  │
  └─ 最终文本 → hdc rport 8795 → tools/finals_semantic_bridge.py
                                  ├─ 固定决赛短语：确定性路径
                                  ├─ 其他自然语言：DeepSeek
                                  └─ Product Agent 8790 → Gateway 8787 → IoTDA → 实体设备

工程请求：finals semantic bridge → demo/codearts_plan_cli.ps1 → codearts run ... --sandbox -f PLAN_ONLY prompt
```

## 1. 一次性准备

### 1.1 仓库

```powershell
git switch finals/integration
git pull
```

### 1.2 运行环境

以下资产必须已经存在：

```text
.local/venv/                     普通 Python 运行环境
.local/kws-venv/                 CPython 3.11 + sherpa-onnx KWS
.local/models/...                小星 KWS 模型
.local/sis-sdk/                  Huawei SIS SDK
.local/gateway/config.json       真实 IoTDA 多设备映射
.local/secrets/deepseek.env      DeepSeek 配置
.local/secrets/codearts.env      CodeArts CLI 三键文件
```

`start_finals_real.ps1` 会在缺失时直接失败，不静默降级。

### 1.3 CodeArts CLI

决赛固定使用 CLI，不使用 CodeArts GUI 自动点击。

```powershell
codearts --version
# 必须精确为 26.8.8

codearts debug skill
# 应至少看到：
# create-device
# evolve-device
# inspect-aiot-project
# propagate-interface-change
# record-engineering-memory
# verify-engineering-change

pwsh -NoProfile -File .\engineering\tools\codearts-env-launcher.ps1 -ValidateOnly
```

最后一条成功应出现：

```text
CODEARTS_ENV_VALIDATION_OK
```

也可直接检查决赛 CLI 入口：

```powershell
pwsh -NoProfile -File .\demo\codearts_plan_cli.ps1 -ValidateOnly -WorkDir .
```

预期：

```text
[PASS] CodeArts CLI 26.8.8
CODEARTS_FINALS_CLI_READY
```

### 1.4 平板 HAP

本次已经修改 `RelayVoiceSession.ets`：播报时暂停麦克风，播报结束再恢复。因此首次演练前必须把最新源码重新构建、签名并覆盖安装到平板。

构建：

```powershell
pwsh -NoProfile -File .\harmony\build.ps1 -Clean
```

unsigned HAP 默认位于：

```text
harmony/entry/build/default/outputs/default/entry-default-unsigned.hap
```

当前机器的签名材料和脚本在 Git-ignored `.local/`。按 `harmony/docs/TABLET_VOICE_RUNBOOK.md` 第 4 节完成签名，然后：

```powershell
hdc list targets
hdc -t <设备ID> install -r <signed.hap>
hdc -t <设备ID> shell "bm dump -n com.xingshan.jiebangguashuai" | Select-String versionName
```

覆盖安装成功后再进入下面的每次演练流程。

## 2. 每次演练前

准备：

- 平板 USB 连电脑并保持亮屏；
- ROOM_NODE 与 ENV_NODE 已上电并能上报；
- 实体灯一开始不需要手工设置，启动脚本会通过正式 Agent 路径重置为 `REMOTE + OFF`；
- 不手工启动 Gateway、Agent、bridge、relay，避免占用 8787/8790/8795/8796；
- CodeArts 不需要打开 GUI；CLI 会在第三幕自动弹出可见终端；
- 平板音量调到现场可听见的水平。

如果上一轮未正常停止：

```powershell
pwsh -NoProfile -File .\demo\stop_finals_real.ps1
```

## 3. 一键启动

在仓库根目录打开 **PowerShell 7**：

```powershell
pwsh
```

先准备三个本机路径/值：

```powershell
$gatewayCred = '<你的 Huawei IoTDA 凭据目录>'
$sisCsv      = '<你的 Huawei SIS AK/SK CSV 路径>'
$projectId   = '<cn-north-4 对应项目 ID>'
```

启动：

```powershell
pwsh -NoProfile -File .\demo\start_finals_real.ps1 `
  -GatewayCredentialDir $gatewayCred `
  -SisCredentialCsv $sisCsv `
  -SisProjectId $projectId
```

脚本依次完成：

1. CodeArts CLI 26.8.8 / secret / PLAN_ONLY launcher preflight；
2. 真实 Gateway 8787，`control_owner=agent`；
3. Product Agent 8790；
4. Finals semantic bridge 8795；
5. Huawei SIS 真实 ASR cloud preflight；
6. 预热固定 TTS：`我在。`、`已开灯。`、回家回复、`正在启动码道。`；
7. `voice.finals_relay` 8796，KWS 强制 `required`；
8. 通过 Product Agent 把现场基线重置为 `ROOM_NODE ONLINE / REMOTE / OFF`；
9. 真实读取 `ROOM_NODE + ENV_NODE` 验证“现在屋里什么状态”；
10. 自动建立平板 `hdc rport 8795/8796`；
11. 自动带部署参数启动星居 AI；
12. 输出 `FINALS READY` 和固定台词。

任何一步失败都不要继续说台词，先处理该步错误。

## 4. 固定演示流程

### 第一幕：实时空间状态 + 实体控制

说：

> 小星小星

预期平板直接播报：

> 我在。

等「我在」播完，再说：

> 现在屋里什么状态

回答来自 Product Agent 两个真实快照：

- ROOM_NODE：PIR、明暗、灯开关、AUTO/REMOTE；
- ENV_NODE：温度、湿度。

回答内容随现场真实读数变化，不背固定数值。

随后说：

> 把灯打开

链路仍经过 Product Agent 授权闸门、Gateway、IoTDA、设备 ACK 和状态回读。平板语音请求自动走同一授权接口，不弹第二次人工确认。

成功后：

- 实体灯必须真实亮；
- 平板播报：`已开灯。`

### 第二幕：持久化习惯 / 回家场景

重新说：

> 小星小星

平板：

> 我在。

再说：

> 我马上回家

默认持久化偏好只在记忆库为空时预置：

```text
灯光模式       AUTO
灯光亮度       65%
窗帘           OPEN
空调温度       26 °C
```

当前已注册且可真实执行的是灯光模式，因此 Agent 会真实切换 `AUTO`。亮度、窗帘、空调保持为记忆目标，不伪造实体动作。

固定播报：

> 欢迎回家。已按你的习惯准备：灯光自动、亮度65%、空调26度、窗帘打开。当前已接入的灯光模式已执行。

现场说明时可补一句：

> Agent 会先读记忆形成空间目标，再按当前 Capability Registry 执行已有能力；尚未接入的设备目标只保留，不伪造成功。

### 第三幕：从运行闭环切换到开发闭环

重新说：

> 小星小星

平板：

> 我在。

再说：

> 小星，我有一个新的空气质量传感器，帮我接进系统。

固定决赛路径识别为工程请求，不经过设备控制白名单；平板先播报：

> 正在启动码道。

随后电脑出现可见 CodeArts CLI 窗口，并自动执行：

```text
codearts run <受控任务说明> --sandbox --title ... -f <PLAN_ONLY prompt>
```

码道只做：

- 需求分类；
- 当前仓库/Registry/Schema/Skill 基线检查；
- 缺口分析；
- 跨层影响；
- R1/R2/R3/R4 计划；
- Acceptance Matrix。

现场到这里结束，不等待 coding、云端写入、编译或烧录。

## 5. 每一幕之间的节奏

- 「我在。」完全播完后再说下一句；
- 每次任务回答播完后至少等约 1 秒再说下一次「小星小星」，让 relay 完成回声排空并回到 KWS；
- 第三幕说工程需求后看电脑，不再继续对平板说话；
- 如果现场 ASR 把一句话识别错，不解释，等待重新回到「等小星」后再说一遍。

## 6. 正常结束

```powershell
pwsh -NoProfile -File .\demo\stop_finals_real.ps1
```

它会：

- 只停止本轮记录的 voice relay / semantic bridge / Product Agent 进程；
- 通过 Gateway 自己的安全停机流程排空请求；
- 恢复设备 `AUTO` 并确认恢复成功；
- 删除本轮 `.local/demo/finals-real-state.json`。

不要直接强杀 Gateway。

## 7. 当前真实边界

- KWS 当前在现场电脑本地运行，不是 OpenHarmony 平板 native KWS；可表述为“边缘侧本地唤醒，唤醒后才启用 Huawei SIS ASR”。
- “我马上回家”会真实执行当前已注册的灯光模式能力；亮度、窗帘、空调仍是持久化目标，不应宣称实体已经改变。
- CodeArts 使用 CLI 且自动开始 PLAN_ONLY；不现场 coding，不烧录。
- 环境状态回答必须来自当次 ROOM_NODE / ENV_NODE 新鲜快照；节点 STALE/OFFLINE 时不应继续演示。
