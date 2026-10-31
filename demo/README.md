# 现场 Demo 组件

## 个性化应用入口

新版本从 `pwsh -NoProfile -File ./demo/start_personalized.ps1` 开始本机体验：场景教学、
确认保存、跨会话恢复、临时例外、纠正、遗忘、账号隔离；另有经历反馈、需确认的条件规律、
双向共同约定、有预算的计划修正和实际事件依据展示。
运行入口仍是 `tools/finals_semantic_bridge.py --personalized`，默认本地规则、设备未连接。
增加 `-Understanding maas` 可启用已实测的 DeepSeek V4.1 Flash；密钥隐藏输入、不落盘，
支持自然对话核对情况、反馈原因和临时修正，设备动作依然需要独立授权。
v0.4 增加当前问题的选项式澄清和短答承接、分句状态判断及旧任务幂等兼容；
可用 `python -m demo.evaluate_personalization --help` 查看有限的本地/MaaS 固定对话检查入口。
v0.5 增加暂停、插问、恢复、取消与只讨论意图；`python -m demo.evaluate_personalization_multiturn --help`
提供固定的连续对话检查，输出误解、目标遗漏和多余澄清计数，不能视为普遍准确率。
完整用法和证据边界见 [`../tools/personalization/README.md`](../tools/personalization/README.md)。
旧决赛入口不再自动预置个人习惯；仅显式 `--seed-demo-preferences` 才能加载旧演示数据。

本目录只放可重复、无硬件副作用的演示编排与输入边界。正式设备动作仍只能经 Product Agent 的 requests、authorizations、tasks、snapshot 四接口执行。

## 运行演示回归用的解释器

整目录回归用 `.local/venv/bin/python.exe`（Python 3.12.7，已含 jsonschema 与 PyYAML）：

```powershell
.local/venv/bin/python.exe -B -m unittest discover -s demo/tests -v
```

系统 `python`（MSYS2/MinGW 3.12.7）缺少 jsonschema，会让 Schema 相关用例以 `ModuleNotFoundError`
失败；`jsonschema`/`PyYAML` 是软件校验依赖，不是应用运行依赖。

## 语义桥

`semantic_bridge.py` 提供唯一的 `submit_natural_language(text)`：语音、键盘与 Harmony Mock 输入应使用同一接口。它输出以下之一：

- `AGENT_REQUEST`：仅对已被 Product Agent 精确接受的“开灯”“关灯”“AUTO/REMOTE”“灯开了吗”生成 canonical text；
- `CLARIFICATION`：否定、取消、模糊或未知句，不派发；
- `PREFERENCE`：交给后续 `PreferenceMemory`，当前不伪造已保存；
- `CODEARTS_PLAN`：交给后续固定 `PLAN_ONLY` 演示，当前不启动 CLI。

运行 15 句固定回归：

```powershell
python -m unittest demo.tests.test_semantic_bridge -v
```

## 偏好记忆

`PreferenceMemory` 只持久化 `preferred_temperature`、`preferred_light_mode`、`preferred_curtain_position` 三个值；默认文件在 Git 忽略的 `.local/demo/preferences.json`。它使用原子替换写入，重启后可恢复，但不含账号、云端凭据、设备 ID 或任何命令。偏好如何转成 Agent 请求仍必须另经语义、授权与回读链路。

```powershell
python -m unittest demo.tests.test_preference_memory -v
```

## CodeArts PLAN_ONLY

`plan_only.py` 只为已分类为 `CODEARTS_PLAN` 的原始文本生成固定、无副作用的演示 Prompt。它不启动 CLI；现场调用器需要另行传入该 Prompt，且只能在 `READ_ONLY_AUDIT` 条件满足时启动。生成器拒绝设备控制句，避免把“开灯”误变成工程规划。

```powershell
python -m demo.plan_only '我想增加一个空气质量传感器'
```
