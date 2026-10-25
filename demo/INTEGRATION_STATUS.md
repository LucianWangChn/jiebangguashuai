# 决赛演示整合状态

状态核对：2026-09-16。所有结论区分软件 E1 与真机 E5。

## 已完成的软件链（E1）

- Cangjie Product Agent 内置常驻 `AutonomySupervisor`，与正式 `RealGatewayAdapter` 共用同一 Gateway 边界；后台 heartbeat、SSE 订阅、STALE/OFFLINE suspend、ONLINE fresh-resync 后 resume 已有自动化测试。
- `motion_changed false→true` 会重新读快照并进入 `AgentRuntime → Planner → Tool → verify`，Supervisor 不直接控制设备。
- Product Agent 提供 `GET/POST /api/v1/autonomy`，Agent 级自动灯光和物理设备 `control_mode=AUTO` 已明确分离。
- `PreferenceMemory` 持久化自动灯光与温度偏好；“按我的习惯来”应用 Agent autonomy，不伪造温控能力。
- `tools/finals_semantic_bridge.py` 已演进为 LLM Gateway / Conversation Orchestrator；“Semantic bridge”只作为兼容文件名和旧称。LLM 可识别意图与组织回复，但设备动作不能绕过 Product Agent。
- `voice/conversation.py` 已形成 `finalText → request → PENDING_AUTHORIZATION → authorize → final result` 客户端边界。
- `voice/speech_tool.py` 已形成统一播报 Tool：协议固定话术预缓存，动态回复按文本哈希缓存；`xiaoxing.py` 只在 Product Agent 真正要求授权时进行第二轮语音确认。
- `demo/start_finals.ps1`、`doctor_finals.ps1`、`stop_finals.ps1` 已具备；默认 Mock Gateway，真实 Gateway/自治均需显式选择。
- CodeArts `PLAN_ONLY` Prompt 已可稳定生成；现场 `-Launch` 使用 CodeArts Agent 桌面 UI 自动填入，Enter 保留人工确认。

## 已通过的自动化证据

- Cangjie：Scenario A/B/C、正式 AutonomySupervisor、RealGatewayAdapter、Product Agent service、HTTP black-box 均通过。
- Python：ConversationClient、SpeechTool、PreferenceMemory、决赛偏好语义、确定性 semantic regression、Mock autonomy 单测通过。
- Python 关键模块 `py_compile` 通过。
- `start_finals.ps1` 在干净 localhost fixture 下实际出现 `AutonomySupervisor state=ENABLED availability=ONLINE`。

这些都属于软件 E1，不代表真实板卡、平板或扬声器 E5。

## 仍为 NOT_RUN / 待联合真机

- Harmony 平板上的 native KWS / AudioCapturer 最终集成与真人 20+20 唤醒测试。
- 平板 `finalText → LLM Gateway → Product Agent → speech → 实际扬声器` 连续端到端演示。
- 真 PIR → Gateway SSE → 常驻 Supervisor → Planner → 真灯。
- 真板断电导致 STALE/OFFLINE、重新上电后 fresh snapshot resync 与自治恢复。
- CodeArts 桌面 GUI 连续 5 次启动/粘贴稳定性；目前仅 Prompt 生成稳定性有 5 次软件证据。

## 当前接口约定

电脑端：Product Agent `8790`，LLM Gateway `8795`，可选 Voice relay `8796`。平板不要直连 Gateway；最终文本只进入 LLM Gateway/Product Agent 边界。真实设备写操作仍由 Product Agent 的授权、Planner、Tool 和 Gateway admission 共同约束。
