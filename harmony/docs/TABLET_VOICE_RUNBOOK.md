# 平板语音现场运行手册（刘川负责部分）

> 目标：拿起平板说一句话（当前需先点一次「手动唤醒」），最终文本经 Wi-Fi 进入电脑上的 Product Agent，
> 授权后真实灯亮。全程不使用 `hdc rport`。
> 相关边界见 [`VOICE_MODEL_SETUP.md`](VOICE_MODEL_SETUP.md) 与 [`../README.md`](../README.md)。

## 0. 拓扑

```text
平板（麦克风 + 语音状态机）
  ├─ ws://<电脑局域网IP>:8795  → 电脑 voice.relay → 华为 SIS 流式 ASR（最终文本）
  └─ http://<电脑局域网IP>:8790 → 电脑 Product Agent → Gateway → IoTDA → ROOM_NODE（真实灯）
```

平板不持有 Gateway Token、IoTDA 凭据或华为云 AK/SK；ASR/TTS 的凭据全部留在电脑。

## 1. 电脑侧准备

```powershell
# 1) relay：必须显式允许局域网，并设置 >=24 字符令牌（只注入当前进程）
$env:VOICE_RELAY_TOKEN = '<至少 24 字符随机令牌>'
python -m voice.relay --host 0.0.0.0 --port 8795 --allow-lan

# 2) Product Agent：绑定到局域网地址（不是 127.0.0.1），令牌独立于 relay 令牌
$env:JBG_AGENT_API_TOKEN = '<Agent API Token>'
$env:GATEWAY_API_TOKEN   = '<Gateway Token>'
$env:JBG_GATEWAY_BASE_URL = 'http://127.0.0.1:8787'
powershell -ExecutionPolicy Bypass -File .\agent\run.ps1 --serve 0.0.0.0 8790

# 3) 环境自查（不访问云端）
python -m voice.doctor
```

确认 Windows 防火墙允许 8795/8790 入站，且平板与电脑在同一热点/局域网。

## 2. 部署注入（安装后启动一次）

`EntryAbility` 只接受受控启动参数，源码内没有任何默认地址或令牌：

```powershell
hdc shell aa start -a EntryAbility -b com.xingshan.jiebangguashuai `
  --ps jbg.productAgent.baseUrl  http://<电脑局域网IP>:8790 `
  --ps jbg.productAgent.apiToken <Agent API Token> `
  --ps jbg.productAgent.principal harmony-user `
  --ps jbg.productAgent.lightingDeviceId room_node_01 `
  --ps jbg.voice.relayUrl ws://<电脑局域网IP>:8795 `
  --ps jbg.voice.relayToken <relay 局域网令牌>
```

约定：

- `jbg.voice.relayUrl` 必须是 `ws://` 或 `wss://`，且**不能**是 `127.0.0.1 / localhost`（那是平板自身）。
- `jbg.voice.relayToken` 与 relay 的 `VOICE_RELAY_TOKEN` 必须一致，长度 ≥24。
- 需要限制演示时长时可加 `--ps jbg.voice.commandTimeoutSeconds 15`（允许 5–30 秒）。
- 需要临时关闭语音入口时加 `--ps jbg.voice.manualWakeEnabled false`。

## 3. 现场操作顺序（今日验收目标）

1. 打开应用 → 底部对话界面出现「语音（小星）」卡片，状态为“未开始”。
2. 点「开始聆听」→ 首次弹出麦克风授权 → 允许后状态变为“等待唤醒”。
3. 点「手动唤醒」（native KWS 未集成前的替代动作）→ 状态变为“已唤醒 / 聆听中”。
4. 说“帮我把灯打开”→ 卡片显示 interim，随后显示最终文本；对话区出现同一条 `user` 消息。
5. Product Agent 返回授权请求 → 平板弹窗确认 → 真实灯亮，并以回读结果判定成功。
6. 点「停止」回到“未开始”。任何环节报错都会在卡片上显示明确原因。

> 今日终点（与分工约定一致）：**“帮我把灯打开”能经平板 Wi-Fi 到达电脑并真实亮灯，哪怕仍需手点一次授权确认。**
> 唤醒词“小星小星”属于 native KWS 桥，未完成前不对外宣称。

## 4. 常见失败与判读

| 现象 | 含义 | 处理 |
|---|---|---|
| 卡片显示“语音未配置：…” | 部署参数缺失/非法（含 relay 指向环回地址、令牌过短） | 按第 2 节重新注入并重启应用 |
| “未获得麦克风权限，语音识别不可用” | 授权被拒或系统未给权限 | 系统设置中授权麦克风后重试 |
| “无法连接语音 relay” | 平板与电脑不在同一网络、端口未放行、relay 未以 `--allow-lan` 启动 | 检查热点、防火墙、relay 启动参数 |
| “识别超时（N 秒内未获得最终文本）” | 未说话、网络抖动或 relay/SIS 未就绪 | 先跑 `python -m voice.doctor --cloud`，再重试 |
| “语音服务错误：SIS.xxxx” | 云端订阅/鉴权问题 | 属电脑侧凭据与订阅问题，交由王晨旭处理 |
| 识别文本出现但设备未动 | 大概率是 `STALE/OFFLINE` 或授权被拒 | 看状态栏与授权弹窗；`请求受理 ≠ 实体闭环验证` |
