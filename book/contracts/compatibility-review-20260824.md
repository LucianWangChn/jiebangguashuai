# DRAFT Contract Compatibility Review — 2026-08-24

本审查只覆盖 R1/R2 软件证据，不授予云端写、串口、烧录、复位或实体操作权限。

## OpenHarmony / Harmony — Product Agent `0.1-draft1`

结论：**保持 DRAFT，软件兼容性通过 E1。**

已成立：

- Cangjie Product Agent 实现 requests、authorizations、tasks、snapshot 四接口；
- Token 分离、主体绑定、请求幂等、冲突和 UNKNOWN 保守语义已有单测与 HTTP 黑盒；
- Harmony 页面只消费四接口，不持有 Gateway URL/Token、IoTDA/MQTT 凭据或底层 Command；
- Stage 工程元数据、INTERNET 权限、EntryAbility 与受控 Want 参数注入已进入仓库；
- DevEco/Hvigor 已完成 ArkTS 类型检查并生成 unsigned HAP。

未成立：

- HAP 签名、安装与目标系统 API 兼容；
- 真机到 Product Agent 的网络、证书与 Token 注入；
- 真实客户端对 4xx、5xx、超时、同 ID 恢复和进程重启的互操作；
- Product Agent → 正式 Gateway → IoTDA/设备 → 客户端的实体闭环。

因此不能升 RC，也不能把 unsigned HAP 当作产品 E2E 证据。

## Environment Sensing `0.2-env-draft1`

结论：**保持 DRAFT，生产者/消费者软件兼容性通过 E1。**

已成立：

- JSON Schema、Gateway Runtime/API、Cangjie Adapter/Tool 与 Harmony environment 分支使用同一版本和范围；
- ENV_NODE/ROOM_NODE 双 profile 已由真实外部 WS63 SDK clean build；
- 软件测试覆盖异构 Schema、设备归属、状态/事件/命令隔离和错误 envelope 拒绝。

未成立：

- `env_node_01` 仍为 UNBOUND 草案，不是活动 Device Registry 事实；
- 真实传感器型号、接线、串口、SLE peer、启动和读数未验证；
- 云表示仍在 `BRIDGE_SUBDEVICE` 与聚合桥接语义之间待决，R3 exact-model 尚未授权；
- 尚无云端回读、烧录、实体读数或完整主链证据。

因此不能升 RC，也不能把 E1 clean build 或 fixture 读数解释为真实温湿度能力。

## 不变量

正式产品主链继续固定为：

```text
Harmony / OpenHarmony ↔ Product Agent ↔ Gateway ↔ IoTDA/设备
```

Harmony 不得直连 Gateway。所有未知硬件和云事实继续保持 `null / UNKNOWN`。
