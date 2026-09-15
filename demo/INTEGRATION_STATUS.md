# 决赛演示整合状态

本目录与 `voice/` 已从长期 CodeArts 分支移植到当前 `main` 基线，避免把 8 月 24 日以来的旧工程状态整体回灌。

已整合：

- `voice/`：本地唤醒、华为 SIS ASR/TTS、局域网 relay、doctor 与回归脚本；
- `demo/`：安全语义分类、PreferenceMemory、CodeArts PLAN_ONLY prompt；
- `harmony/.../voice/VoiceController.ets`：平板语音状态机与可替换 KWS/ASR/dispatcher 接口。

当前边界：

- Harmony 主页面仍使用 9 月 4 日 `main` 上已实机验证的 UI/Agent 链；本次没有用旧分支 `index.ets` 覆盖它。
- `VoiceController` 目前是可集成基础，不声称 R901 已完成 native KWS 或 AudioCapturer 真机接入。
- `demo/semantic_bridge.py` 是无副作用、fail-closed 的演示分类器；现有 `tools/semantic_bridge.py` 仍是正式 DeepSeek/Product Agent 桥，二者不要混用为同一进程入口。
- PreferenceMemory 已有持久化实现和单测，但尚未注入仓颉 Product Agent 的正式 MemoryPipeline。

下一步真机整合应以当前 `main` 为唯一基线：先把平板音频输入接到 `VoiceController`，最终文本仍进入正式 Product Agent 请求链；再做 Wi-Fi E5、唤醒率、ASR 延迟和断网回退验收。
