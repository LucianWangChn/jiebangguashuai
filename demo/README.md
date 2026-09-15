# 现场 Demo 组件

本目录只放可重复、无硬件副作用的演示编排与输入边界。正式设备动作仍只能经 Product Agent 的 requests、authorizations、tasks、snapshot 四接口执行。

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
