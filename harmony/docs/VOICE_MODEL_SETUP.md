# 平板语音：模型与部署说明（当前状态：待 native KWS 集成）

> 状态核对日期：2026-09-15。本文件只描述**平板（OpenHarmony / ArkTS）**侧的语音边界与模型部署要求。
> 桌面端链路见 [`../../voice/README.md`](../../voice/README.md)。

## 当前平板侧已经成立的部分（E1：静态检查 + HAP 构建）

- `harmony/entry/src/main/ets/voice/VoiceController.ets`：语音状态机（`IDLE / LISTENING_WAKEWORD / AWAKE /
  LISTENING_COMMAND / RECOGNIZING / DISPATCHING / ERROR`）与四个可替换接口。
- `VoiceDeployment.ets`：relay 地址 / 局域网令牌 / 超时 / 手动唤醒开关，全部来自受控部署注入，缺配置即 fail closed。
- `MicrophonePermission.ets`：运行时申请 `ohos.permission.MICROPHONE`；拒绝或异常返回 false，不静默降级。
- `MicrophoneSource.ets`：16 kHz / 16-bit / 单声道 PCM 采集（`AudioCapturer`，40 ms 帧）。
- `RelayAsrClient.ets`：`ws(s)://` + `Authorization: Bearer <局域网令牌>` 的 relay 客户端，协议为
  `{"type":"start"}` → PCM → `{"type":"end"}`，解析 `asr_result{text,final}` 等事件；令牌不进日志。
- `MicrophoneCommandRecognizer.ets`：按「配置 → 权限 → 连接 relay → 采集上传 → 最终文本」顺序编排，任何一步失败即释放资源并报错。
- `WakeWordDetectors.ets`：`ManualWakeWordDetector`（显式手动唤醒）与 `UnavailableKwsWakeWordDetector`（fail closed）。
- `harmony/entry/src/main/ets/pages/index.ets` 的 `VoiceCard`：语音状态、开始聆听 / 手动唤醒 / 停止按钮，
  最终文本经 `submitVoiceText()` → `AgentClient.submitRequest()` 进入既有 Product Agent 四接口。

## 尚未成立的部分（不能对外宣称）

- **平板本地唤醒词（“小星小星”）没有实现。** 当前 UI 的“手动唤醒”是一次显式按键，不监听麦克风、不识别唤醒词。
- **native KWS 桥没有构建。** 目标结构是 ArkTS → N-API → arm64 native（sherpa-onnx int8 KWS + tokens + keywords）。
- **真机项全部未验证**：麦克风权限弹窗、16 kHz 采集实际帧、平板 → 电脑 Wi-Fi relay、ASR 最终文本、
  端到端时延、平板 HAP 安装与交互，均未在 R901 上执行。

## 模型文件放置与打包策略（native 桥落地时执行）

模型与运行时**不入库**，只放本机 Git 忽略目录，再由构建期显式打包：

| 内容 | 本机位置（Git 忽略） | 说明 |
|---|---|---|
| int8 KWS 模型 | `.local/models/kws/<model>.onnx` | 例：`sherpa-onnx-kws-zipformer-zh-en-3M-*` 的 int8 版本 |
| tokens | `.local/models/kws/tokens.txt` | 与模型配套，不可与旧版本混用 |
| 关键词文件 | `.local/models/kws/keywords.txt` | 只包含“小星小星”等唤醒词 |
| 推理运行时（可选） | `.local/models/kws/lib*.so` | 仅在目标 ABI 上验证过才允许打包 |

要求：

1. 记录来源、版本、SHA-256、字节数、获取日期到本文件的“模型登记”小节（见下），并在变更时更新。
2. 打包前确认 `chunk-8` 分块与关键词分数/阈值；这些参数只影响检测等待，不改变“未唤醒不上传音频”的边界。
3. HAP 只允许包含 KWS 模型、tokens、关键词文件与（可选）推理运行时；
   **华为云 AK/SK、SIS Python SDK、桌面 TTS 缓存一律不得进入 HAP**。
4. 平板侧不保存云端凭据：ASR/TTS 全部经现场电脑的 `voice.relay` 完成。

## 模型登记（落地时填写，当前为空）

| 文件 | 版本 | SHA-256 | 字节数 | 获取日期 | 备注 |
|---|---|---|---|---|---|
| （待填） | | | | | |

## 验收顺序（与 `项目目标与能力路线/README.md` 的 P1 一致）

1. `hdc install` 后打开应用，页面显示语音卡片状态为“未开始”，且不存在任何云端凭据。
2. 点「开始聆听」→ 申请麦克风权限 → 状态变为“等待唤醒”。
3. 点「手动唤醒」→ 状态依次为“已唤醒 / 聆听中 / 识别中”，并显示 interim 文本。
4. 说出“帮我把灯打开”→ 屏幕显示最终文本，并作为 `user` 消息进入对话区。
5. 实体动作仍需授权确认；任务结果以真实回读为准（`请求受理 ≠ 实体闭环验证`）。
6. 集成 native KWS 后，用同一套步骤复测，并把「手动唤醒」替换为唤醒词；**未完成前不得声称支持唤醒词**。
