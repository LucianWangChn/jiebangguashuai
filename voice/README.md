# 小星语音：本地唤醒 + 华为 SIS 云端流式 ASR/TTS

## 边界

平板持续运行极小的本地 KWS，仅判断是否说出“小星小星”。唤醒后，平板通过受鉴权的局域网 WebSocket 将 **16 kHz / 16-bit / 单声道 PCM** 发送给电脑上的 `voice.relay`；电脑使用华为 SIS WebSocket SDK 连接云端实时 ASR，并把中间/最终文字回传平板。这样不会把 AK/SK 或长时效云端凭据放入 HAP，也不会在未唤醒时上传音频。

`voice.relay` 只处理音频和识别事件；Harmony 收到最终文本后仍调用既有 `submitNaturalLanguage(text)`/Product Agent 边界。语义桥可放在该文本入口之后，不能在语音模块中绕开授权或直接控制设备。

SIS 设置为：`pcm16k16bit`、`chinese_16k_general`、`interim_results=yes`、`vad_tail=700 ms`、最大单次 30 秒。可仅在本机进程用 `SIS_VAD_TAIL_MS=200..2000` 调参，不能把一次测试的值当作所有网络和说话方式下的延迟承诺。

`vad_tail` 是"说完之后等多久才收口"。2026-09-15 平板真机实测：250 ms 时自然说出的「帮我把灯打开」被截成「帮我把灯」——"灯"后的换气停顿就够云端提前出最终结果。改到 700 ms 后同一句一次通过（interim `把` → `把灯` → `把灯打开`，final `把灯打开。`）。代价是收口慢 450 ms，可接受。

### 上行音频必须成块发送

厂商 SDK 的 `send_audio(data, byte_len=4000, sleep_time=0.06)` **按 4000 字节切片、每片发完 `time.sleep(0.06)`**（SDK 注释建议切片 2000–20000 字节）。平板一帧只有 1280 字节（40 ms 音频），如果每帧单独调用一次，就是 60 ms 睡眠换 40 ms 音频，只有 **0.67× 实时**；relay 的接收循环再等着这个调用，websockets 便停止读 socket，平板的发送队列塞满后 `send` 静默丢帧。当时实测平板送来 30 秒，relay 只收到 11.24 秒（**37%**）。

两层修复：

1. `SisAsrSession` 把帧攒到 `SIS_AUDIO_FLUSH_BYTES = 8000`（4000 的整数倍，2 个整片，不再有半片浪费一次睡眠）再调用一次 `send_audio`，`finish()` 先冲掉余量再发 `END`；摊销后约 **2× 实时**，且到达 SIS 的音频字节一个不少。
2. `voice.relay` 用独立 drain 任务消费有界队列（`MAX_PENDING_FRAMES = 400`），接收循环绝不等云端写入；`end` 时先等队列排空再收口。

修复后实测：电脑侧按实时节奏喂 500 帧 / 20.00 秒 PCM，`push_wall=20.01 s`（零反压），relay 侧确认收到 `640000 bytes = 20.00 s`；同一会话内 `send_audio` 累计耗时从 61.5 ms/次降到 19.6 ms/次。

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
python -m voice.relay --host 0.0.0.0 --port 8795 --allow-lan
```

LAN 监听默认拒绝无 Bearer Token 的客户端。平板配置由部署层注入 `ws://<电脑局域网IP>:8795` 和 `VOICE_RELAY_TOKEN`，不得在源码中写默认 IP、Token 或华为云凭据。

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

## 正式桌面链路：本地 KWS → SIS ASR → SIS RTTS

`xiaoxing.py` 已替代上述 Windows Speech Recognizer 验证器作为桌面端正式原型：

1. 本地默认使用 `sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20` 的 int8 Zipformer KWS，仅匹配“小星小星”。它使用较短的 `chunk-8` 流式分块；模型与运行时仅放在 Git 忽略的 `.local/`。旧 `wenetspeech-3.3M-2024-01-01` 安装可用 `--model-dir` 显式回退，不能默认替代新版。
2. KWS 命中后才打开 SIS 实时 ASR，向云端发送 16 kHz PCM；未唤醒音频绝不发送。
3. 启动 KWS 后会在后台预取两段固定的 RTTS 音频“我在，请说指令”“请确认”，并仅写入 Git 忽略的 `.local/voice-runtime/`；唤醒后若缓存就绪便直接播放，不为固定提示再等待一次云端 TTS。任何动态文本仍按需调用 RTTS。此验证器不会发送任何设备命令。

`xiaoxing.py` 的 KWS 麦克风帧为 80 ms，已唤醒的 ASR 上传帧为 40 ms；SIS SDK 收尾等待默认收紧到 0.3 秒（仅可在 `0.2..2.0` 秒之间通过 `SIS_CLOSE_WAIT_SECONDS` 调整）。这三项都服务于交互时延，不改变“未唤醒音频不上云”的边界。

使用只在子进程中读取 AK/SK 的启动器。把实际 CSV 路径作为参数传入，**不要把密钥粘贴到命令行或写入文件**：

```powershell
$credentialCsv = 'D:\path\to\your\credential.csv'
powershell -NoProfile -ExecutionPolicy Bypass -File .\voice\run_xiaoxing.ps1 -CredentialCsv $credentialCsv
```

可先只验证真正的本地 KWS，不打开麦克风、也不访问云端：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\voice\run_xiaoxing.ps1 `
  -CredentialCsv $credentialCsv --fixture .\.local\sis-asr-fixture.wav
```

当前 KWS 参数 `keywords_score=1.5`、`keywords_threshold=0.25` 已在 Windows 合成语音夹具上通过，不能代表真人效果。真人环境还必须记录至少 20 次唤醒和 20 次非唤醒话语的漏唤醒/误唤醒；若仍存在明显漏唤醒，应先以这组录音校准关键词分数/阈值，再考虑针对“小星小星”的轻量 KWS 微调，而不是把常驻模块替换为桌面级大 ASR。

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
