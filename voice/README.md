# 小星语音：本地唤醒 + 华为 SIS 云端流式 ASR/TTS

## 边界

平板持续运行极小的本地 KWS，仅判断是否说出“小星小星”。唤醒后，平板通过受鉴权的局域网 WebSocket 将 **16 kHz / 16-bit / 单声道 PCM** 发送给电脑上的 `voice.relay`；电脑使用华为 SIS WebSocket SDK 连接云端实时 ASR，并把中间/最终文字回传平板。这样不会把 AK/SK 或长时效云端凭据放入 HAP，也不会在未唤醒时上传音频。

`voice.relay` 只处理音频和识别事件；Harmony 收到最终文本后仍调用既有 `submitNaturalLanguage(text)`/Product Agent 边界。语义桥可放在该文本入口之后，不能在语音模块中绕开授权或直接控制设备。

SIS 设置为：`pcm16k16bit`、`chinese_16k_general`、`interim_results=yes`、`vad_tail=250 ms`、最大单次 30 秒。250 ms 保留了高于 200 ms 的端点余量，同时比原型的 350 ms 更快；可仅在本机进程用 `SIS_VAD_TAIL_MS=200..2000` 调参，不能把一次测试的值当作所有网络和说话方式下的延迟承诺。

## 凭据与启动

不要把 AK/SK、Token 或主账号 CSV 加入 Git、HAP、日志或本目录。用一个本机受控启动器为子进程注入：

```powershell
$env:HUAWEICLOUD_SIS_AK = '<仅当前进程>'
$env:HUAWEICLOUD_SIS_SK = '<仅当前进程>'
$env:HUAWEICLOUD_SIS_PROJECT_ID = '<当前区域项目 ID>'
$env:HUAWEICLOUD_SIS_REGION = 'cn-north-4'
$env:SIS_SDK_PATH = (Resolve-Path .\.local\sis-sdk)
$env:VOICE_RELAY_TOKEN = '<至少 24 字符的随机局域网令牌>'

python -m voice.doctor
python -m voice.doctor --cloud
python -m voice.relay --host 0.0.0.0 --port 8796 --allow-lan
```

LAN 监听默认拒绝无 Bearer Token 的客户端。平板配置由部署层注入 `ws://<电脑局域网IP>:8796` 和 `VOICE_RELAY_TOKEN`，不得在源码中写默认 IP、Token 或华为云凭据。

官方 WebSocket SDK 安装在 Git 忽略的 `.local/sis-sdk`，示例：

```powershell
python -m pip install --target .\.local\sis-sdk `
  https://sis-sdk-repository.obs.cn-north-1.myhuaweicloud.com/python/huaweicloud-python-sdk-sis-1.8.6.tar.gz
```

当前对话播报使用 `synthesize_realtime_wav(text, output_path)`：它按 SIS RTTS 的
`/v1/{project_id}/rtts` WebSocket 接口获取 16 kHz PCM 后在本机封装 WAV。保留的
`synthesize_wav(text, output_path)` 是另一项短文本 REST TTS（`/tts`）服务，只有单独订阅
`stts` 时才使用；不能以其结果判断实时 TTS（`rtts`）是否开通。输出应落在 `.local/`，由平板/播放器负责播放。

截至 2026-09-15，根账号在 `cn-north-4` 的实时 ASR 已将本机中文 WAV 流式识别为“小星小星。”和“打开灯。”；实时 TTS（RTTS）已返回并播放 16 kHz 音频。短文本 REST TTS 调用仍返回 `SIS.0004`，但它是独立的 `stts` 子服务，不能代表实时 TTS 的订阅状态。`python -m voice.synthesize` 只调用已验证的 RTTS：

```powershell
python -m voice.synthesize --text '你好，我是小星。' --output .\.local\xiaoxing.wav
```

要对任意 WAV 做真实流式 ASR 文本回归，使用：

```powershell
python -m voice.verify_cloud_asr --wav .\.local\command.wav --expect '小星小星。' --expect '打开灯。'
```

## 电脑端真机唤醒验证（不依赖云端凭据）

`verify_wake.ps1` 是给开发电脑使用的交互验证器：它使用 Windows 已安装的中文语音识别器在本地监听“小星小星”，唤醒后用中文系统语音播报“我在”，本地听写一句指令，再播报“请确认”。确认只记录到终端，**绝不控制设备、绝不上传音频**。

先只测试扬声器：

```powershell
powershell -ExecutionPolicy Bypass -File .\voice\verify_wake.ps1 -SelfTest
```

再插好麦克风、确保 Windows 已向 PowerShell/终端授予麦克风权限后运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\voice\verify_wake.ps1
```

交互顺序：`小星小星` → “我在，请说指令” → 任意一句指令 → “请确认” → `确认` / `取消`。这是电脑声卡、麦克风和本地唤醒的真机验证；产品的平板 KWS 和唤醒后的 SIS 流式 ASR 仍按上文 relay 链路验收。

## 正式桌面链路：本地 KWS → SIS ASR → LLM/Agent → Speech Tool

`xiaoxing.py` 现在验证的是完整的软件会话顺序，而不是“任何指令都先确认”的固定脚本：

1. 本地 int8 KWS 只监听“小星小星”；命中后才打开 SIS 实时 ASR，未唤醒音频不上云。
2. ASR 最终文本经 `voice.conversation.ConversationClient` 发送到电脑 `8795` 的 LLM Gateway。LLM 可识别意图，但设备动作仍只能转给 Product Agent。
3. 查询或无副作用结果直接生成口语回复；只有 Product Agent 返回 `PENDING_AUTHORIZATION` 时才播放预缓存“这个操作需要确认，要执行吗？”，并启动第二轮 ASR。
4. 用户确认后才调用 `/api/v1/authorizations`；最终执行结果必须来自 `Planner → Tool → Gateway → readback`。取消/超时不会发送批准。
5. `SpeechTool` 负责播报：固定协议话术后台预缓存，动态 LLM 回复按完整文本 SHA-256 缓存并通过 SIS RTTS 合成；不使用 Windows SAPI 作为正式 fallback。

这意味着 LLM 决定“说什么”，Speech Tool 只负责“把已决定的文字可靠地说出来”。固定唤醒、确认、取消、超时、重试和网络异常话术不需要额外 LLM 调用，以降低交互延迟。

`xiaoxing.py` 的 KWS 麦克风帧为 80 ms，唤醒后的 ASR 上传帧为 40 ms。接入 LLM 后，意图识别和动态回复都设有短超时；LLM 不可用时应保守降级为 Product Agent 已验证结果或固定错误提示，不能为了流畅而猜测设备状态。

使用只在子进程中读取 AK/SK 的启动器：

```powershell
$credentialCsv = '<credential-csv>'
powershell -NoProfile -ExecutionPolicy Bypass -File .\voice\run_xiaoxing.ps1 -CredentialCsv $credentialCsv
```

可先只验证真正的本地 KWS，不打开麦克风、也不访问云端：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\voice\run_xiaoxing.ps1 `
  -CredentialCsv $credentialCsv --fixture .\.local\sis-asr-fixture.wav
```

当前 KWS 参数只在受控夹具上有软件证据。真人环境仍必须记录至少 20 次唤醒和 20 次非唤醒话语；平板最终 `KWS → SIS ASR → LLM Gateway → Product Agent → SpeechTool/扬声器` 仍属于真机 E5 联调，不因桌面 Python 链完成而自动视为已完成。

## OpenHarmony 迁移边界

桌面脚本只是验证同一条算法链，**不是**把 Python 或 Windows 音频层搬进 HAP。平板端的目标分层固定为：

```text
ArkTS VoiceController / VoiceState
          ↓ N-API
arm64 native KWS bridge（sherpa-onnx C/C++ API + int8 KWS + keyword 文件）
          ↓ 唤醒后
ArkTS WebSocket PCM client → 电脑 voice.relay → SIS RASR
```

- 常驻端侧只打包 int8 KWS、tokens 和关键词文件；华为云 AK/SK、SIS Python SDK、桌面 TTS 缓存均不进入 HAP。
- `chunk-8` KWS 是为低流式检测等待而选，不代表 OpenHarmony 已可直接运行 ONNX。迁移前须为目标 OpenHarmony ABI 编译 native bridge，验证 N-API 生命周期、麦克风 16 kHz PCM、模型资源加载、后台前台切换、耗电与 20+20 真人唤醒集。
- 若目标系统不能直接使用 ONNX Runtime，需在同一 N-API 接口下替换为可验证的端侧推理后端；在真机完成构建、安装和唤醒率测试前，状态一律是“待迁移验证”，不能称平板已集成。

## 平板协议

建立 WebSocket 后先发送 `{"type":"start"}`；随后发送 PCM 二进制帧；结束时发送 `{"type":"end"}`。服务端会回送 `cloud_connected`、`asr_started`、`asr_result`、`asr_ended` 或 `asr_error`。`asr_result.text` 为空时不能派发给 Agent。

## 证据

- `python -m voice.doctor`：仅校验本机环境，不访问云。
- `python -m voice.doctor --cloud`：真实建立 ASR 会话并发送 100 ms 静音，验证认证、端点和 `START` 回调；不证明麦克风、唤醒率、识别准确率或平板网络。
- 真机验收还要记录：本地 KWS 唤醒率、ASR 最终文本、端到端延迟、断网提示、Agent 派发和 TTS 播放。
