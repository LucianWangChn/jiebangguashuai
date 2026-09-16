# 决赛演示整合状态

> 事实源更新时间：2026-09-16。决赛现场以 `voice/TODAY_2026-09-16.md` 与本文为准；旧 Runbook 中“手动唤醒 / 人工 Enter”等描述若冲突，以这里的最新边界为准。

## 已整合

- `voice/`：本地 KWS 唤醒、华为 SIS 流式 ASR/RTTS、局域网 relay、doctor 与回归脚本；
- Harmony 平板语音链：进入页面自动武装，语音任务沿原授权接口自动执行，动态回答可送 RTTS；
- `tools/finals_semantic_bridge.py`：DeepSeek 语义桥 + 有界持久化偏好记忆；
- `demo/`：AutonomySupervisor 状态机、CodeArts PLAN_ONLY prompt、决赛启动/自检脚本；
- CodeArts 入口：新设备需求可自动打开 CodeArts Agent、填入受控 PLAN_ONLY Prompt，并**自动按 Enter 提交**。

## 决赛预置偏好记忆

当 `.local/demo/preferences.json` 为空时，finals semantic bridge 会一次性写入：

- 灯光模式：`AUTO`
- 灯光亮度：`65%`
- 窗帘位置：`OPEN`
- 空调温度：`26 °C`

用户可以直接说“按我的习惯来”。当前 Product Agent 已注册且真实可执行的相关能力只有灯光控制模式，因此：

- `灯光模式 AUTO`：进入 Product Agent → 授权 → Gateway 的真实执行链；
- `灯光亮度 65%`、`窗帘 OPEN`、`空调 26 °C`：作为结构化长期偏好被命中和展示，但在相应设备/Tool 正式注册前保持 `deferred`，不会伪造执行成功。

后续用户说“记住……”会更新本地持久化偏好，不覆盖为默认值。

## CodeArts 开发闭环当前边界

现场链当前完成到：

```text
自然语言新设备需求
→ DeepSeek 判断 codearts_dev
→ 生成受控 PLAN_ONLY Prompt
→ 打开 CodeArts Agent
→ 自动粘贴 Prompt
→ 自动按 Enter
→ CodeArts 开始工程规划
```

`PLAN_ONLY` 明确禁止修改仓库、云端写操作、设备注册、串口、烧录和实体控制。因此“自动 Enter”只是自动启动规划，不等于自动 coding / build / flash。后续 APPLY、编译、烧录暂不进入现场主演示。

## 运行闭环当前边界

主机侧 KWS → SIS ASR → 语义桥 → Product Agent → SIS RTTS 已逐项验证；平板到真实灯的语音实体闭环在 2026-09-15 已跑通。2026-09-16 新增的自动唤醒与平板播音还需要一次完整真人串联留证：

```text
“小星”
→ “把灯打开”
→ 实体灯 OFF→ON
→ 状态回读 SUCCESS
→ 平板播报动态回答
→ 自动回到等待下一轮唤醒
```

平板扬声器竞态修复已经提交并安装，但真人最终复测仍是 P0。

## AutonomySupervisor 当前边界

`demo/autonomy_supervisor.py` 已有：

- ONLINE / STALE / OFFLINE 安全门；
- STALE/OFFLINE 自动 suspend；
- 恢复 ONLINE 后 fresh snapshot resync；
- `motion_detected=true` 且环境暗时生成“开灯”意图；
- 动作仍交 Product Agent，不直接绕过 Gateway 控灯；
- deterministic Mock tests。

尚未完成：后台常驻进程、真实 Gateway 事件订阅、心跳巡检，以及“真实 PIR → Agent → 灯”的实体闭环。因此现在不能把它描述成已经上线的自主空间 Supervisor。

## 当前 P0 / P1

### P0：现场必须完成

1. 平板真人播音确认；
2. “小星 → 开灯 → 回读 → 小星回答”连续多轮真机复测并录屏；
3. CodeArts 自动 Enter 在决赛电脑分辨率/窗口布局下复测；
4. 统一真实现场启动脚本与 `hdc rport`；
5. 更新 `TABLET_VOICE_RUNBOOK.md`，删除旧的手动唤醒、人工 Enter 描述。

### P1：完成 P0 后继续

1. AutonomySupervisor 后台常驻 + 真实 Gateway 事件；
2. PreferenceMemory 后续接入仓颉 Product Agent 正式 MemoryPipeline；
3. 为真实设备补充亮度、窗帘、空调 Tool 后，让“按习惯来”从部分执行升级为完整多 Tool 执行；
4. CodeArts 从 PLAN_ONLY 向受控 APPLY 扩展，但不把现场烧录作为主演示依赖。
