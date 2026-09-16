# 平板语音现场运行手册

> 目标：平板常驻离线 Native KWS 监听，说「小星小星」本地唤醒，直接说出控制指令；
> 语音经电脑轻量中继流式上华为云 SIS 实时 ASR，经语义桥与 Product Agent 完成物理闭环（真实灯亮），
> 小星语音播报反馈，随后自动回到等待唤醒状态。
> 全程平板通过手机热点 Wi-Fi 直连电脑，脱离 USB 数据线束缚。

## 0. 现场网络与拓扑架构

现场电脑与平板连接同一手机热点（无 AP 隔离），平板通过局域网 Wi-Fi 直连电脑服务：

```text
平板（OpenHarmony 真机，屏幕常亮，前台常驻）
  │
  ├─ [端侧离线] 麦克风 16 kHz 常驻采音 → NativeKwsWakeWordDetector (sherpa-onnx Zipformer int8)
  │             * 未唤醒前：PCM 仅在端侧内存消耗，0 字节出端，不上云、不上电脑
  │
  ├─ [命中唤醒] 状态机切换为 COMMAND_ASR
  │             * ws://192.168.43.39:8796  ──→ 电脑 finals_relay (局域网轻量中继) ──→ 华为云 SIS ASR (700ms vad 收口)
  │                                                                            ←── SIS RTTS (回传 PCM)
  │
  └─ [最终文本] 文本进入 Product Agent
                * http://192.168.43.39:8795 ──→ 电脑 tools/semantic_bridge.py (局域网暴露)
                                                   ──→ 电脑 127.0.0.1:8790 (Product Agent 核心隔离)
                                                   ──→ 电脑 127.0.0.1:8787 (Gateway 核心隔离)
                                                   ──→ 华为云 IoTDA ──→ ROOM_NODE (真实灯亮)
```

### 安全与凭据隔离红线
1. **凭据安全**：平板客户端不持有华为云 AK/SK，不持有 Gateway Token 或 IoTDA 凭据。
2. **内层隔离**：Gateway (`8787`) 与 Product Agent (`8790`) 严格绑定 `127.0.0.1`，禁止向局域网暴露；仅语义桥 (`8795`) 与语音 relay (`8796`) 监听 `0.0.0.0` 接受局域网连接。
3. **配置持久化**：
   - 电脑端：Token 持久化存储于 `.local/demo/finals-secrets.json`，服务重启自动复用；
   - 平板端：首次启动可通过右上角「网络设置」弹窗输入电脑 IP 并测试连接；配置通过 `@ohos.data.preferences` 存入 `jbg_finals_config`，冷启自动加载。
   - 备用方式：仍支持通过 USB + `hdc rport` 隧道模式运行（加 `-UseHdc`）。

端口分工（电脑主机）：

| 端口 | 监听地址 | 进程 | 作用 |
|---|---|---|---|
| 8787 | `127.0.0.1` | `gateway` | IoTDA 设备网关，内层保护 |
| 8790 | `127.0.0.1` | `agent.exe` | Product Agent 决策核心，内层保护 |
| 8795 | `0.0.0.0` | `semantic_bridge.py` | 语义桥，接受平板控制请求 |
| 8796 | `0.0.0.0` | `voice/finals_relay.py` | 语音 ASR/TTS 轻量中继 |

启动脚本：`.local\tmp\run_relay_8796.ps1`（relay）、`.local\tmp\run_bridge_8795.ps1`（语义桥）。

> 语义桥必须带 `NO_PROXY='*'` 启动。本机 IE 代理指向已失效的 `127.0.0.1:7897`，Python 会从注册表继承它，DeepSeek HTTPS 调用会以 `SSL: UNEXPECTED_EOF_WHILE_READING` 失败，而 `curl` 直连同一域名是通的（401）。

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

## 7. 已跑通的真机验收（2026-09-15）

一次完整的平板语音闭环，全部为设备实测：

| 环节 | 证据 |
|---|---|
| 说完整句 | 平板卡片 interim `把灯。` → final `识别文本：把灯打开。`（`SIS_VAD_TAIL_MS=700`） |
| 提交 Agent | 对话区 `把灯打开。` 23:26:33 → `Product Agent / 已完成：Completed` 23:26:36 |
| 授权 | 代码路径 `handleSubmittedTask` 收到 `PENDING_AUTHORIZATION` 必定弹「实体动作授权」框等人工点；语义桥 `set_light` 只做 canonical 改写并转发，不代授权 |
| 任务记录 | `GET /api/v1/tasks?request_id=ui-1789485993549-35837` → `SUCCESS`，`Planner, Tool and readback completed` |
| 实体与回读 | 灯 `OFF` → `ON`，`control_mode=REMOTE`，`seq=515`，`last_state_age_ms=108` |
| 任务日志 | 平板事件日志 `23:26:36 TASK ui-1789485993549-35837 → SUCCESS` |

第二次（修复后）复跑，短句同样通过：`识别文本：开灯。` 23:39:57 → `已完成：Completed` 23:40:02，灯 `OFF → ON`（seq 785）。

**怎么判定授权确实走了人工确认**：从「提交 Agent」到「Completed」两次分别是 3 秒和 5 秒。语义桥对 `chat_reply` 是本地即时返回（实测 <1 秒），设备动作路径则必须弹框等人工点；这几秒就是弹框等待，不是自动授权。

两个曾经真实咬人的坑（都已修，见 `voice/README.md`）：

1. **`vad_tail=250 ms` 会把一句话截断**。自然说出的「帮我把灯打开」在"灯"后换气即被云端收口成「帮我把灯」。默认值已改为 700 ms。
2. **relay 往 SIS 推音频只有 0.67× 实时**。厂商 `send_audio` 按 4000 字节切片、每片 `sleep(0.06)`，而平板一帧只有 1280 字节，于是 relay 接收循环被拖住、websockets 停止读 socket、平板发送队列塞满后静默丢帧——30 秒只收到 11.24 秒（37%）。现在 `SisAsrSession` 攒到 8000 字节再发，relay 用独立 drain 任务解耦接收，实测 20.00 秒音频 20.01 秒推完、零反压。

## 8. 仍未完成 / 不得对外宣称

- native KWS 唤醒词桥未构建/未验证，唤醒只能手点「手动唤醒」。**因为唤醒是手动的，识别窗口是常开的**：现场环境噪声足以让 SIS 从噪声里出一个 final（实测出现过 `回灯。`、`灯了。` 这类结果），app 会把第一个 final 当指令派发。演示时请保持安静、平板离嘴 20–30 cm；根治办法是 native KWS 门控。
- 平板采集电平偏低：成功那次录音 rms 502 / peak 2258（约 −36 dBFS），正常语音应在 −20 dBFS 左右。靠近说话可显著提升识别率。
- ROOM_NODE 曾出现 `last_state_age` 停滞（`seq` 不推进）导致 Agent 返回 409，需要现场按 RESET；复位后 `boot_id` 会变，旧快照立即作废。
- 平板 USB 掉线时 `hdc list targets` 变 `[Empty]`，`hdc rport` 隧道随之失效，必须重建。
- `hdc file send` 对 ≥512 KB 的文件会写出 0 字节（设备 `/data/local/tmp` 里那一堆 0 字节 `.hap` 都是这么来的）。安装 HAP 请用分片 base64 中转：本地 base64 → 按 ≤100 KB 切片 `file send` → 设备端 `cat` 拼接 → `base64 -d` → `bm install -p`。
