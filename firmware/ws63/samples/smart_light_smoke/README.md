# WS63 Smart Light Smoke

这是 Phase 1 的首个实体外设闭环候选固件，用于验证润和星闪派炫彩灯板的 PIR、光敏数字输出和三路 LED。它不包含 OLED、网络或产品 Agent 逻辑。

## 接口依据

接口来自 `星闪派参考资源/参考资料/1-2-光随境动实验手册.docx`：

| 信号 | 底板接口 | WS63 引脚 | 默认解释 |
| --- | --- | --- | --- |
| PIR | UNKNOWN | GPIO12 / ADC5 | 暂按高电平表示检测到人体，待实物复核 |
| PHO_RES | A9 | GPIO9 / ADC2 | 高电平表示亮环境 |
| RED | D10 | GPIO7 / ADC0 | 高电平点亮 |
| GREEN | A11 | GPIO11 / ADC4 | 高电平点亮 |
| BLUE | A12 | GPIO10 / ADC3 | 高电平点亮 |

指导书将 PIR 和光敏信号描述为经过整形的数字量，因此本固件使用 GPIO 读取，避免把高低状态误解释为连续照度值。上述接线是指导书事实，首次烧录后仍需以实物行为复核。

## 行为

1. 启动时红、绿、蓝各点亮 250 ms，验证三路输出。
2. 输出 `SMART_LIGHT_BOOT`，供 HIL 工具确认固件身份。
3. PIR 和光敏输入连续 3 次采样一致后才接受状态变化。
4. 仅在“有人且环境暗”时同时点亮三路 LED，其余状态关闭。
5. 状态变化时输出 `SMART_LIGHT_STATE,pir=<0|1>,bright=<0|1>,light_on=<0|1>`。

## 验收

- 启动时肉眼观察到红、绿、蓝依次点亮。
- 明亮环境中，无论 PIR 状态如何，三路 LED 均关闭。
- 遮挡光敏电阻且触发 PIR 后，三路 LED 点亮。
- 人离开后，三路 LED 关闭。
- 串口事件与实体行为一致；不一致时先核对模块安装方向和信号极性，不通过修改文案掩盖。

## 集成

从仓库根目录运行：

```powershell
pwsh -File .\tools\ws63\Invoke-Ws63Workflow.ps1 -Action Prepare
```

该工具将本目录同步到 SDK 的独立 `smart_light_smoke` 目录，幂等注册 CMake/Kconfig，并可将当前 `ws63_liteos_app.config` 切换到本示例。修改前快照保存在 `evidence/sdk-overlay/`。

2026-08-21 实板已观察到 RGB 自检并捕获启动标志，但当次包混入了旧 YOCC 对象；隔离重建的新包尚未烧录，完整验收状态仍为 `PARTIAL`。详见 `tools/ws63/RETROSPECTIVE.md`。
