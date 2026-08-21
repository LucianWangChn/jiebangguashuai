# WS63 结果与复盘

> 更新日期：2026-08-21。这里只保留影响复现、联调和比赛验收的结论；原始证据位于 `.local/ws63/evidence/`，不提交 Git。

## 阶段结论

本轮完成了 Gateway 建立前的设备侧基础能力。它为后续 Gateway 和 Agent 提供真实设备入口，但不等于 Gateway 或 Agent 已完成。

| 能力 | 结果 | 证据摘要 |
|---|---|---|
| PIR、光敏、RGB、自检、去抖、AUTO | DONE | RGB 红/绿/蓝/白/灭；PIR 变化使 AUTO 灯 `OFF -> ON -> OFF` |
| OLED 状态页 | PARTIAL | 驱动返回 `oled=ready`，仍需人工确认画面 |
| AUTO/REMOTE、事件、幂等、命令结果 | DONE | AUTO 冲突及 REMOTE ON/OFF 均已实板闭环 |
| Wi-Fi、时间同步、断线重连 | DONE | 板端网络任务已运行并持续 MQTT 心跳 |
| IoTDA 上报、命令、响应、影子回读 | DONE | `PUBLISH rc: 0`、命令同步响应、影子读取成功 |
| Gateway | DONE | 双 Topic、标准命令、ACK、影子回读和本机 API 已接入实板 |
| Agent / OpenHarmony | PARTIAL | Agent Mock 通过；真实 Adapter 与完整 Harmony 工程待联调 |

## 当前验收固件

- 版本：`v0.2.2`
- SHA-256：`c0b2b1b7053da1f2d55535513a7fbb9c270f4f0ac607809b3ea23b1a07e06901`
- 大小：`1,615,208 bytes`
- Memory：ITCM `79.30%`，DTCM `90.99%`，SRAM `37.09%`，PROGRAM `61.46%`
- Build：`20260821-164028-32c59b1f`
- 烧录与启动：`20260821-164405-12d6397c`，结果 `FLASH_SUCCESS_AND_READY`
- 启动标志：`SMART_ROOM_BOOT,v0.2.2`
- 链接隔离：必要运行时对象存在，YOCC 和旧 smart-light 对象不存在
- 当前板端状态：`AUTO / OFF`

## 未烧录源码候选

Gateway 实测发现板上 `v0.2.2` 对成功的 `set_control_mode` 错误编码为 `reported.light.power`。仓库源码已改为 `reported.control_mode`，但遵守本轮 `NO_RESET_NO_FLASH` 约束，没有改变当前板上固件。

- Build：`20260821-182450-0c2eae80`
- 结果：`BUILD_SUCCESS`，旧 `libsamples.a` 已在编译前删除
- SHA-256：`4a2bf8b7c0124bccad49642ad3f1e7d5e6d326aaca21252b1e7b6d49c4e8101b`
- 大小：`1,615,272 bytes`
- Memory：ITCM `79.30%`，DTCM `90.99%`，SRAM `37.09%`
- Link map：全部必要对象存在，课程旧样例对象不存在

Gateway 会把当前板上这一已知旧回执记为 `CONTRACT_VIOLATION`，不把它误报为 MQTT 故障。REST 命令 ACK、完整 state 和影子回读不受影响。

## 端云闭环

- 持续上报：`serial/20260821-164821-041f1a6f`
- 命令闭环：`serial/20260821-170429-dac007b9`
- 云端只读验证：`cloud/20260821-171119-bac80586`
- 云端六步验收：`cloud/20260821-171207-69ba0c7b`
- 完整复位启动与四状态矩阵：`serial/20260821-172055-9b9232ff`
- Gateway presence 纠偏：`.local/gateway/evidence/presence-roundtrip.json`，`presence=false,power=ON -> set_light OFF -> ACK/state/shadow OFF`

六步命令序列均符合预期，并最终恢复 AUTO：

1. 设置 AUTO，成功。
2. AUTO 下开灯，返回 `MODE_CONFLICT`。
3. 设置 REMOTE，成功。
4. 开灯，成功并回读 ON。
5. 关灯，成功并回读 OFF。
6. 恢复 AUTO，成功。

每条命令均捕获到 `IOTDA_COMMAND_RECEIVED`、`command_result` 和后续状态/事件上报。最终设备影子为：

```json
{"brightness":80,"power":"OFF","presence":false}
```

云端已有设备 `SmartLight_01`。电脑端和板端均已通过设备级鉴权，因此“未创建设备”不是本轮问题。

IoTDA 产品的 `smarthome` 服务现已精确收敛为真实板端能力：属性 `power/presence`，命令 `set_light(power)` 与 `set_control_mode(mode)`。产品 ID 和设备 ID 未变，课程遗留温湿度、空调、窗帘及 brightness 模型字段已删除。设备影子 API 仍可能返回历史 `brightness=80` 缓存；该键已不属于现行物模型，也不参与控制。

完整复位日志捕获到新 `boot_id=boot-0adaeec6cc536e33`，并依次出现 `SMART_ROOM_BOOT`、`WIFI_CONNECTED`、`TIME_SYNC,source=ntp`、`IOTDA_MQTT_CONNECTED` 和 `IOTDA_PUBLISHED`。同一启动周期还覆盖四种输入组合：仅 `motion=true && bright=false` 时灯为 ON，其余三种均为 OFF。

## 契约适配边界

Device Contract 与 IoTDA 现均使用 `set_light { power: "ON" | "OFF" }`。Gateway 对 Agent 暴露 RC1 command/state/ToolExecutionResult，对 IoTDA 使用 v5 标准命令 API；Agent 不依赖 MQTT Topic、云设备 ID 或历史物模型字段。

## 固化经验

### 烧录监督与复位

BurnTool 输出可能被命令通道缓冲，不能因暂时没有终端输出就判断烧录未运行。应实时读取本轮 `state.json`、`flash.log`，或执行 `workflow.ps1 -Action Watch`。下载前 RESET 进入下载流程；下载完成后必须再次 RESET 才会启动新应用。串口监听应在第二次 RESET 前启动；单独复位验收使用 `Monitor -PromptReset`，由脚本在串口就绪后发出声音和弹窗提醒。

### 旧固件污染

Kconfig 关闭旧样例不代表增量构建中的 `libsamples.a` 已清除。构建必须删除这个可再生归档、重新生成固件，并用 map 同时确认新对象存在、旧对象不存在。使用假配置编译出的固件不得进入标准烧录路径。

### 课程 MQTT 通道

课程 2-1/2-2 和 SDK `wifi/smart_home` 的 WS63 设备侧路径使用 `tcp://...:1883`。2-2 的 `8883` 是 Python 应用侧 MQTTS 数据转发通道，不能套用设备 ID/secret。当前 1883 路径用于课程兼容与本阶段验收；生产部署仍需补齐链路加密边界。

SDK 全局启用 MBEDTLS 时，即使 URI 为 `tcp://`，Paho 仍引用 `SSLSocket_*` 符号，因此 CMake 必须保留 `SSLSocket.c` 和 `SSLSocket_mbedtls.c`。是否真正使用 TLS 由 URI 和 connect options 决定。

### IoTDA 鉴权

本项目参考凭据验证的动态密码算法为 timestamp 作 HMAC key、device secret 作 message。管理 API 则必须使用专属 IoTDA endpoint、匹配区域的 project ID、IAM password token 和正确 Instance-Id；直接以 AK/SK 调用标准端点曾返回 `IOTDA.000021`。

## 剩余验收

1. 人工确认 OLED 页面内容和刷新是否正常。
2. 后续补充 30 分钟稳定性和实体影像证据；它们不阻塞 Gateway 最小闭环开发。
3. Gateway 已生成 `presence=false -> OFF` 实板证据；下一次真实 PIR 触发补充 `true -> ON` 证据，再把 Agent 真实 Adapter 接入本机 API。
