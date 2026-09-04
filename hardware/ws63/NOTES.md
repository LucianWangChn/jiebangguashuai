# WS63 结果与复盘

> 更新日期：2026-09-02。这里只保留影响复现、联调和比赛验收的结论；原始证据位于 `.local/ws63/evidence/`，不提交 Git。

## 2026-09-02 实板状态更新：ROOM_NODE（SLE G）烧录与 env↔room SLE 联调

本轮由用户授权执行一次 R4 烧录（单次 YES），并完成只读串口联调；未动云、未装平板。

### room 板 A01：SMART_ROOM → ROOM_NODE（SLE 桥接 G 端）升级

- 固件：ROOM_NODE profile `ws63-liteos-app_all.fwpkg`
  - SHA-256：`7fb4f02ce916d5fc0d96e3a206656045329dc0f1027d73300c7fe30b0a9867a9`
  - 大小：`1,618,472 bytes`；构建：`ROOM_NODE-20260902-184943-6a50a645`（map_validation.valid=true，含 smart_room/device_runtime/env_wire_codec/sle_gateway_server/iotda_mqtt，排除 env_node/aht20/sle_env_client）
- 烧录：`2026-09-02 22:03:37–22:07:28`，结果 `FLASH_SUCCESS_AND_READY`（evidence: `.local/ws63/evidence/hil/20260902-220336-04278547`），BurnTool 全 7 段 100%。
- 串口：本次为 **COM9**（PnP `USB\VID_1A86&PID_7522\5&28CF2CD7&0&9`）；仓库基线记录的 COM3 已是蓝牙口，每次连接都需重新 PnP 复核。
- 启动标志：`SMART_ROOM_BOOT,v0.2.2,schema=0.1-rc1,device_id=room_node_01`；本日观察 boot_id：`boot-fd8bcf25a526cde5`（烧录验证）、`boot-8716f80374262770`（冷启动全程）。
- 冷启动链（evidence: `.local/ws63/evidence/serial/20260902-221256-8b15ed2e`）：boot → `SMART_ROOM_BOOT` → `IOTDA_MQTT_LIBRARY_READY` → `ROOM_SLE_SERVER_READY,status=0x0,service=0x10,property=0x11` → 本地 AUTO 闭环实测（PIR/光敏变化 → 灯 OFF→ON→OFF，seq 1–9 打印）→ env 接入 `ROOM_SLE_LINK,state=CONNECTED` → `ROOM_ENV_LINK,device_id=env_node_01,state=ONLINE,dropped=0`。
- 断链恢复实测：env 板 RESET → `ROOM_SLE_LINK,state=DISCONNECTED,reason=0x7` → G 自动重新广播 → 约 1 秒内 `ROOM_SLE_LINK,state=CONNECTED`（双侧时间戳对齐）。

### env 板（COM10，未绑定资产）

- 串口 COM10（PnP `USB\VID_1A86&PID_7522\6&274593AF&0&2`）只读观察：板载固件 banner `ENV_NODE_BOOT,v0.2.2-aht20,wire=v1,frame_bytes=36`（boot nonce 本日观察 `8a39762a`、`6c3a68e8`）。注意：**板上固件版本标签 `v0.2.2-aht20` 与仓库 `firmware/app/env_node.c` 的 `ENV_NODE_VERSION "0.1.0-draft"` 不一致** —— 该板当前镜像来自更早/他处构建，尚未以当前仓库 ENV_NODE 源码重建；但与今晚 ROOM_NODE 的 SLE 参数互操作正常。
- AHT20 实测：`ENV_NODE_SENSOR_READY,type=AHT20,bus=I2C1,addr=0x38,scl=15,sda=16`；周期读数 T≈29°C、RH≈45% 连续（`ENV_NODE_SAMPLE,seq=…,status=OK`）。
- SLE 客户端：register/scan 正常；连接 room G（对端 addr `11:**:**:**:55:66`）后 `sle_ready=1`、帧发送 `send=0`。
- evidence: `.local/ws63/evidence/serial/20260902-214704-055c9bdf`、`20260902-220939-c0c622e0` 等。

### 遗留问题（不阻塞本轮验收，但阻塞后续云端链路与 env 数据面证明）

1. **room 主循环疑似停摆**：冷启动后约 15–20 秒内状态/事件打印正常，之后 5 秒周期 `DEVICE_JSON` 与 env 帧的 `ENV_DEVICE_JSON` 不再出现（Blinky/Wi-Fi 等其他任务打印正常）。怀疑与 Wi-Fi/MQTT 离线时出站队列积压阻塞 `smart_room_task` 有关（v0.2.2 时代云端在线未暴露）；**根因未验证**，修复需代码级排查 + 重新构建 + 新授权重烧。
2. **room Wi-Fi 扫描 0 AP**：`scan_results cnt 0`（配置热点不在范围内/未开）；云端链路需 2.4GHz 热点可达后验证。
3. 镜像内存在 SDK blinky 示例任务噪音（“Blinky working.” 每 500ms）；map 守卫未禁止该对象，建议后续构建排查。
4. env 帧是否被 G 正确解码（`ENV_DEVICE_JSON`）尚未观察到，因问题 1；SLE 链路本身已 CONNECTED/ONLINE。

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
- SHA-256：`4a2bf8b7c0124bccad49642ad3f1e7d5e6d326aaca21252b1e7b6d49c4e8101b`
- 大小：`1,615,272 bytes`
- Memory：ITCM `79.30%`，DTCM `90.99%`，SRAM `37.09%`
- Build：`20260821-182450-0c2eae80`
- 烧录与启动：`20260821-211228-2390af84`，结果 `FLASH_SUCCESS_AND_READY`
- 启动标志：`SMART_ROOM_BOOT,v0.2.2`，`boot_id=boot-56c8660a81d71904`
- 链接隔离：必要运行时对象存在，YOCC 和旧 smart-light 对象不存在
- 当前板端状态：`AUTO / OFF`

## command_result 修复验收

旧固件对成功的 `set_control_mode` 错误编码为 `reported.light.power`。修复版已烧录；新启动周期真实消息为：

```json
{
  "command": "set_control_mode",
  "status": "SUCCESS",
  "reported": {"control_mode": "REMOTE"}
}
```

清空应用侧历史积压后再次启动 Gateway，当前 `boot_id` 的 `contract_violation_count=0`、`last_error=""`，停止时恢复 AUTO 成功。

## 端云闭环

- 持续上报：`serial/20260821-164821-041f1a6f`
- 命令闭环：`serial/20260821-170429-dac007b9`
- 云端只读验证：`cloud/20260821-171119-bac80586`
- 云端六步验收：`cloud/20260821-171207-69ba0c7b`
- 完整复位启动与四状态矩阵：`serial/20260821-172055-9b9232ff`
- Gateway presence 纠偏：`.local/gateway/evidence/presence-roundtrip.json`，`presence=false,power=ON -> set_light OFF -> ACK/state/shadow OFF`
- 修复版烧录：`hil/20260821-211228-2390af84`，BurnTool 100%、启动标志和新 boot_id 均已捕获
- Gateway 双向 PIR：新 boot 下真实 `presence=true -> ON` 与 `presence=false -> OFF` 均通过 ACK、state 和影子回读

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

早期完整复位日志捕获到 `boot_id=boot-0adaeec6cc536e33`，并依次出现 `SMART_ROOM_BOOT`、`WIFI_CONNECTED`、`TIME_SYNC,source=ntp`、`IOTDA_MQTT_CONNECTED` 和 `IOTDA_PUBLISHED`。修复版启动产生 `boot_id=boot-56c8660a81d71904`，云端 ONLINE 与双向 PIR 策略再次通过。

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

## 2026-09-03 凌晨：SLE 摄取隔离修复（room 任务不回归）

需求约束：修复 env SLE 停摆时必须保证 room 灯控/状态/云上报不回归。
方案：把 SLE G 启动、env 轮询/解码/入队从 `smart_room_task` 全部移入独立 `EnvBridge` 任务（`smart_room.c`，prio 26 < 主任务 24），主任务不再调用任何 SLE API。
实测（隔离版 sha `a87c3409bce4c658f9a77661da5d9a0b274329eca794068f7ce601d525a758c2`，build `ROOM_NODE-20260903-001228-479de0f7`；evidence `.local/ws63/evidence/serial/20260903-001758-a3bd0029`）：
- env 在启动 130ms 内接入（ROOM_SLE_LINK CONNECTED / ROOM_ENV_LINK ONLINE）；
- **room 主任务 150 秒心跳每秒不断、5s 周期状态、WiFi/MQTT 连接后持续上报云**（boot-837a250f42be0367，seq 1→68）——无回归；
- EnvBridge 任务在 env 接入后 ~1s 停（ENV_BRIDGE_HEARTBEAT 仅 1 次），`ENV_DEVICE_JSON` 仍未出现 → SLE 栈层停摆根因仍在，但已被完全隔离，不再影响 room。
- 另确认：完整 ROOM_NODE 在 WiFi 已连接条件下 env 接入后主任务仍会停（sha 20ab3220 版），排除"WiFi 扫描共存"假设。

结论：room 侧已按约束修复并验证；env 数据面待 SLE 栈根因（建议下一步在 EnvBridge 任务内加异常转储/降级策略，或 SDK 驱动层查 SLE 连接后行为）。

## 2026-09-02 深夜：ROOM_NODE 主循环停摆定位（与 SLE 链路强相关）

背景：ROOM_NODE（SLE G）实板启动后，只要 env T 的 SLE 链路建立，`smart_room_task` 就在约 1–2 秒后停止打印（无周期状态、无心跳），而 WiFi/网络任务与 SLE 栈回调继续运行。此现象在所有变体（带/不带 blinky、OLED 渲染开/关）下均可复现。

实证排除（每次均烧录实测）：
- blinky 示例抢占 GPIO7（RED）——已修复（overlay 关闭 `SAMPLE_SUPPORT_BLINKY`，`device.json` map 增加 `blinky_demo` 禁止项），停摆依旧；
- OLED I2C 渲染卡死——渲染禁用后停摆依旧；
- MQTT 离线出站队列——`enqueue_item` 满时丢包不阻塞（实测 `IOTDA_OUTBOUND_DROPPED` 且运行不受影响）；
- 心跳探针确认 app 在 `env_link=1` 后 ~1–1.5s 停止（boot-96d22b97 等 5 次启动一致）。

决定性对照：**禁用 `sle_gateway_server_start()` 后，app 60 秒以上稳定**（每秒心跳、5 秒周期状态、AUTO 灯控事件全部正常，boot-173504125cc8bb8c；evidence `.local/ws63/evidence/serial/20260902-234104-68807022`）。⇒ **停摆由 SLE G server/链路活动触发**，根因在 SLE 栈与桥接集成侧（疑 SLE 连接后栈内行为与 WiFi 扫描共存的驱动交互，或服务端回调上下文问题），机制未最终定位，需 SDK/驱动级调试（备选方向：异常转储捕获、SLE 配对/安全参数、与 WiFi 共存配置、或把 env 摄取移入独立任务并加看门狗）。

本轮保留的修复（已在源码与构建守卫中）：
- `install-overlay.ps1`：profile 选择显式关闭 `CONFIG_SAMPLE_SUPPORT_BLINKY`（消除 GPIO7 抢占与日志噪音）；
- `hardware/ws63/config/device.json`：三处 forbidden 列表加 `blinky_demo\.c\.obj` 回归护栏。

板上当前固件为 SLE-G-禁用稳定版（sha `f4a8ad84…`，非目标 ROOM_NODE 语义）；仓库源码已还原为干净 ROOM_NODE（无探针/无禁用），最终 artifact 见 `.local/ws63/evidence/build/ROOM_NODE-20260902-…`（重建后）。在 SLE 集成修复前，SLE env 桥接数据面（`ENV_DEVICE_JSON`）无法在板上闭环。

## 剩余验收

1. 人工确认 OLED 页面内容和刷新是否正常。
2. 后续补充 30 分钟稳定性和实体影像证据；它们不阻塞 Gateway 最小闭环开发。
3. 把 Agent 真实 Adapter 接入本机 Gateway API，完成 Agent 到实板的跨层验收。
4. env 数据面：在 EnvBridge 隔离基础上继续定位 SLE 栈停摆根因；Gateway 侧补 env_node_01 桥接路由与云表示（R3）。
