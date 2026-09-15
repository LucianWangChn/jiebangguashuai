# 平板语音现场运行手册（刘川负责部分）

> 目标：拿起平板说一句话（当前需先点一次「手动唤醒」），最终文本经电脑上的 Product Agent
> 解析与授权后真实灯亮。
> 相关边界见 [`VOICE_MODEL_SETUP.md`](VOICE_MODEL_SETUP.md) 与 [`../README.md`](../README.md)。

## 0. 现场拓扑（以实测为准）

现场热点（REDMI K80）开启了 **AP 隔离**，PC 与平板互 ping 不通，因此平板**无法**用
`http://10.231.6.1:xxxx` 直连电脑。当前唯一可用通路是 **USB + `hdc rport` 反向隧道**：
隧道的设备侧监听地址必然是平板自身的环回地址，所以平板必须使用 `127.0.0.1`。

```text
平板（麦克风 + 语音状态机）
  ├─ ws://127.0.0.1:8796  ─ hdc rport ─→  电脑 voice.relay:8796 → 华为 SIS 流式 ASR（最终文本）
  └─ http://127.0.0.1:8795 ─ hdc rport ─→  电脑 tools/semantic_bridge.py:8795 → Product Agent:8790
                                                                    → Gateway:8787 → IoTDA → ROOM_NODE（真实灯）
```

平板不持有 Gateway Token、IoTDA 凭据或华为云 AK/SK；ASR/TTS 的凭据全部留在电脑。

端口归属（同一台电脑，不能混用）：

| 端口 | 进程 | 说明 |
|---|---|---|
| 8787 | `gateway` | IoTDA 网关，`control_owner=agent` |
| 8790 | Product Agent (`agent.exe`) | 契约 `0.1-draft1` |
| 8795 | `tools/semantic_bridge.py` | DeepSeek 语义桥，平板 `baseUrl` 指向它 |
| 8796 | `voice.relay` | 语音流式 ASR relay，平板 `relayUrl` 指向它 |

## 1. 电脑侧准备

```powershell
# 1) 语音 relay（8795 已被语义桥占用，relay 固定用 8796）
#    启动脚本：.local\tmp\run_relay_8796_lan.ps1（ASCII-only，凭据只注入子进程）
# 2) 语义桥（DeepSeek → Product Agent）
python tools\semantic_bridge.py --port 8795 --agent-base http://127.0.0.1:8790
# 3) Product Agent 与 Gateway 按各自 README 启动（8790 / 8787）
# 4) 环境自查（不访问云端）
python -m voice.doctor
```

## 2. 连接平板并建立隧道

```powershell
$hdc = "C:\Users\Kealy\AppData\Local\OpenHarmony\Sdk\23\toolchains\hdc.exe"
$t   = "<hdc list targets 得到的设备 id>"
& $hdc -t $t shell "echo warmup"          # 必须先热身，否则后续命令报 need connect-key
& $hdc -t $t rport tcp:8795 tcp:8795      # 语义桥隧道（平板 baseUrl）
& $hdc -t $t rport tcp:8796 tcp:8796      # 语音 relay 隧道（平板 relayUrl）
& $hdc -t $t rport tcp:8790 tcp:8790      # 直连 Product Agent（可选，调试用）
```

验证隧道已建立：设备侧 `/proc/net/tcp` 应出现 `0100007F:225B`（8795）与 `0100007F:225C`（8796）。

> `hdc list targets` 变成 `[Empty]` = 平板已从 USB 掉线（休眠 / 拔线 / 断电），
> 不是电脑侧故障；重新上电插线后重建隧道即可。平板休眠或 force-stop 后隧道会失效。

## 3. 部署注入（安装后每次启动）

`EntryAbility` 只接受受控启动参数，源码内没有任何默认地址或令牌：

```powershell
hdc -t <id> shell "aa start -a EntryAbility -b com.xingshan.jiebangguashuai `
  --ps jbg.productAgent.baseUrl  http://127.0.0.1:8795 `
  --ps jbg.productAgent.apiToken <Agent API Token> `
  --ps jbg.productAgent.principal harmony-user `
  --ps jbg.productAgent.lightingDeviceId room_node_01 `
  --ps jbg.productAgent.environmentDeviceId env_node_01 `
  --ps jbg.voice.relayUrl ws://127.0.0.1:8796 `
  --ps jbg.voice.relayToken <relay 局域网令牌> `
  --ps jbg.voice.tunneledRelay true"
```

约定：

- `jbg.voice.relayUrl` 必须是 `ws://` 或 `wss://`，且不允许包含 query/fragment。
- **环回地址默认被拒绝**（fail closed）：`127.0.0.1 / localhost / ::1` 只有在部署层显式注入
  `jbg.voice.tunneledRelay=true`（即 §2 的 `hdc rport` 反向隧道部署）时才被接受。
  这是为了不把“部署地址写错”静默成“连得上但一直失败”。
- `jbg.voice.relayToken` 与 relay 的 `VOICE_RELAY_TOKEN` 必须一致，长度 ≥24。
- `jbg.voice.commandTimeoutSeconds`（5–30，默认 15）可限制单次识别时长。
- `jbg.voice.manualWakeEnabled false` 可临时关闭语音入口。

## 4. 平板 HAP 的构建与安装

平板要求 HAP 带签名块，未签名 HAP 会被 `bm install` 拒绝（`9568320 no signature file`）。
DevEco Studio 的 OpenHarmony 自动签名可以签名，但每次都要人工点 Run；为保证现场可复现，
仓库外（`.local/signing/`）保存了一套由 **OpenHarmony SDK 自带工具链材料**派生的本地签名身份：

1. `hap-sign-tool.jar` + `OpenHarmony.p12`（口令 `123456`）来自
   `C:\Users\Kealy\AppData\Local\OpenHarmony\Sdk\23\toolchains\lib`。
2. `.local\tmp\make_oh_signing.ps1` 从 `OpenHarmony.p12` 取出 *OpenHarmony Application CA*
   私钥，用它签出一对新的应用签名证书（`jbg_app.cer`，链为 应用证书 → 应用 CA → 根 CA），
   并导出 `jbg_app.p12` 供 `hap-sign-tool` 使用。
3. `.local\tmp\build_oh_profile.py` 用 SDK 的 `UnsgnedReleasedProfileTemplate.json` 生成本
   bundle 的 profile（`bundle-name=com.xingshan.jiebangguashuai`，`type=release`，
   有效期延到 2050），再用 `openharmony application profile release` 签名成 `jbg.p7b`。
4. `hap-sign-tool sign-app` 用 `jbg_app_chain.pem` + `jbg.p7b` + `jbg_app.p12` 签出可安装 HAP。

安装与校验：

```powershell
hdc -t <id> install -r <signed.hap>                       # 覆盖安装，保留数据
hdc -t <id> shell "bm dump -n com.xingshan.jiebangguashuai" | Select-String versionName
```

> 本地签名身份、profile 与口令全部只存在于 Git-ignored 的 `.local/`，不进仓库。
> 该流程使“构建 → 签名 → 安装”不需要 DevEco Studio 人工介入，属 E2（构建/安装）证据，
> 不等于真机语音闭环证据。

## 5. 现场操作顺序（今日验收目标）

1. 打开应用 → 底部对话界面出现「语音（小星）」卡片，状态为“未开始”。
2. 点「开始聆听」→ 首次弹出麦克风授权 → 允许后状态变为“等待唤醒”。
3. 点「手动唤醒」（native KWS 未集成前的替代动作）→ 状态变为“已唤醒 / 聆听中”。
4. 说“帮我把灯打开”→ 卡片显示 interim，随后显示最终文本；对话区出现同一条 `user` 消息。
5. Product Agent 返回授权请求 → 平板弹窗确认 → 真实灯亮，并以回读结果判定成功。
6. 点「停止」回到“未开始”。任何环节报错都会在卡片上显示明确原因。

> 终点（与分工约定一致）：**“帮我把灯打开”能经平板到达电脑并真实亮灯，哪怕仍需手点一次授权确认。**
> 唤醒词“小星小星”属于 native KWS 桥，未完成前不对外宣称。

## 6. 常见失败与判读

| 现象 | 含义 | 处理 |
|---|---|---|
| 卡片显示“语音未配置：…” | 部署参数缺失/非法（含 relay 指向环回但未开 `tunneledRelay`、令牌过短） | 按 §3 重新注入并重启应用 |
| “未获得麦克风权限，语音识别不可用” | 授权被拒或系统未给权限 | 系统设置中授权麦克风后重试 |
| “无法连接语音 relay” | 隧道未建立 / relay 未启动 / 令牌不符 | 先看 `hdc rport` 与 §2 的 `/proc/net/tcp` 校验 |
| 语义桥可连但设备不动 | 平板 `baseUrl` 指向了 8790 而演示脚本要的是语义桥 8795 | 改用 8795 |
| “识别超时（N 秒内未获得最终文本）” | 未说话、网络抖动或 relay/SIS 未就绪 | 先跑 `python -m voice.doctor --cloud`，再重试 |
| “语音服务错误：SIS.xxxx” | 云端订阅/鉴权问题 | 属电脑侧凭据与订阅问题，交由王晨旭处理 |
| 识别文本出现但设备未动 | 大概率是 `STALE/OFFLINE` 或授权被拒 | 看状态栏与授权弹窗；`请求受理 ≠ 实体闭环验证` |

## 7. 未完成（不得对外宣称）

- native KWS 唤醒词桥未构建/未验证，唤醒词只能手点。
- 真机端到端语音闭环（说一句话 → 真实灯亮）**尚未跑通**，当前只有 E1（静态边界）与
  E2（构建/签名/安装）证据。
- ROOM_NODE 曾出现 `last_state_age` 停滞（`seq` 不推进）导致 Agent 返回 409，需要现场按 RESET。
