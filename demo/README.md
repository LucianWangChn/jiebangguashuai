# 决赛 Demo 组件

本目录负责可重复的决赛编排、确定性输入边界和软件级验收。真实设备动作仍只能经 Product Agent → Planner → Tool → Gateway 执行；LLM、语音层和演示脚本都不能绕过这条边界。

## 最终入口分层

- `demo/semantic_bridge.py`：纯函数、无副作用的确定性分类器，主要用于固定回归和 `PLAN_ONLY` 生成，不是最终会话 Agent。
- `tools/finals_semantic_bridge.py`：决赛 **LLM Gateway / Conversation Orchestrator**。文件名保留 semantic bridge 仅为兼容现有启动与平板接口。它让接入 LLM 直接识别意图并选择受控能力，但设备动作仍转交 Product Agent。
- `voice/conversation.py`：语音最终文本到 LLM Gateway 的客户端；只有 Product Agent 返回 `PENDING_AUTHORIZATION` 时才进入二次确认。
- `voice/speech_tool.py`：统一播报 Tool。固定协议话术预缓存，动态回复按完整文本 SHA-256 缓存并由华为 SIS RTTS 合成。

因此正式链路是：

```text
ASR finalText / keyboard
        ↓
LLM Gateway（识别意图、组织回复）
        ├─ PreferenceMemory
        ├─ set_autonomy
        ├─ CodeArts PLAN_ONLY
        └─ Product Agent
              ↓
        Authorization → Planner → Tool → Gateway → readback
              ↓
          verified result
              ↓
        LLM spoken reply → SpeechTool
```

## Agent 级自动灯光

“自动灯光”在决赛语义中表示 **Agent autonomy**，不是把物理设备切到 `control_mode=AUTO`。后者会让板端本地规则成为权威，反而绕过 Agent 决策链。

正式 Cangjie Product Agent 已常驻 `AutonomySupervisor`：

```text
RealGatewayAdapter.subscribeEvents()
          + heartbeat getState()
                    ↓
          ONLINE / STALE / OFFLINE
                    ↓
          motion false → true
                    ↓
              fresh snapshot
                    ↓
           AgentRuntime / Planner
                    ↓
               Tool / verify
```

接口：

```text
GET  /api/v1/autonomy
POST /api/v1/autonomy   {"enabled": true|false}
```

`STALE/OFFLINE` 会 `SUSPENDED`；恢复 `ONLINE` 时先重新读取新鲜快照，再恢复自治。默认真实 Gateway 模式不自动启用自治，必须显式 `-EnableAutonomy`。

## 偏好记忆

决赛第一版主动保存两项：

- `preferred_light_mode`：`AUTO` 表示开启 Agent 自动灯光，`REMOTE` 表示关闭 Agent 自动灯光；
- `preferred_temperature`：当前只记忆，不伪造未注册温控动作。

默认持久化到 Git 忽略的 `.local/demo/preferences.json`，重启后恢复。“按我的习惯来”会把自动灯光偏好应用到 `/api/v1/autonomy`，而不是切换物理设备 `control_mode=AUTO`。

## CodeArts PLAN_ONLY

固定句：`我想增加一个空气质量传感器`。

`demo/plan_only.py` 生成只读、无副作用 Prompt；`demo/codearts_plan_only.ps1 -Count 5` 校验生成稳定性。加 `-Launch` 后调用现有 UI 自动化启动 **CodeArts Agent 桌面程序**、打开对话并粘贴 Prompt，最后停在输入框等待人工按 Enter。CLI 只用于环境/Skill 检查，不是现场主演示入口。

Prompt 要求 CodeArts 输出 `CREATE_DEVICE / EVOLVE_DEVICE`、证据缺口、跨层影响、R1-R4 计划和验收矩阵；禁止现场自动改仓库、写云端、烧录或控制真机。

## 一键脚本

```powershell
# 默认 localhost fixture，软件 E1 演示
.\demo\start_finals.ps1

# 真实 Gateway：默认自治关闭
.\demo\start_finals.ps1 -UseConfiguredGateway

# 真实 Gateway 且已完成真机安全验收后，显式开启自治
.\demo\start_finals.ps1 -UseConfiguredGateway -EnableAutonomy

.\demo\doctor_finals.ps1
.\demo\stop_finals.ps1
```

`start_finals.ps1` 会拒绝占用 8790/8795 的未知进程，并回收属于本工作区的旧 Product Agent/LLM Gateway，避免旧进程继承旧 Gateway 环境造成“看似在线、实际接错后端”。

## 软件证据与真机边界

当前可作为软件 E1 证据：Cangjie Supervisor 常驻、SSE/heartbeat 状态机、Planner/Tool/回读、PreferenceMemory、LLM Gateway 路由、ConversationClient、SpeechTool 缓存、PLAN_ONLY 稳定生成和一键脚本。

仍需真机 E5：平板 `finalText → LLM Gateway → Product Agent → SpeechTool/播放`、真实 PIR 事件、真实 `ONLINE → STALE/OFFLINE → ONLINE` 恢复、两块板无线稳定性。未执行前保持 `NOT_RUN`，不能用 Mock 结果替代。
