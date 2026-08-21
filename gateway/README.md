# Gateway 模块

设备侧与 Agent / Harmony 之间的传输边界实现（GATEWAY_MINIMUM_ROUNDTRIP）。

> 状态：`MOCK_ROUNDTRIP_VERIFIED` —— 模拟源最小闭环已验证（REST + WS + 决策），
> 真实 IoTDA 源（`internal/iotda_source.js`）与 Agent `RealGatewayAdapter` 为后续任务。
> 设计依据见 [`DESIGN.md`](DESIGN.md)，契约唯一来源为 `book/contracts/DEVICE_CONTRACT.md`。

## 运行

```powershell
# 模拟源（默认，无硬件/无云端凭据即可跑通最小闭环）
node .\gateway\gateway.js --port 8080

# 自定义设备 id
node .\gateway\gateway.js --port 8080 --device room_node_01
```

启动后输出各接口路径。健康检查：`GET http://127.0.0.1:8080/healthz`。

## 测试

```powershell
# 单元测试（契约层 + 模拟最小闭环）：22 项断言
node .\gateway\tests\run.js

# 产品级集成验证（真实 HTTP/WS 协议模拟 Harmony 页面完整交互）：22 项断言
node .\gateway\tests\integration.test.js
```

退出码 = 失败断言数（0 = 全部通过）。覆盖：
- 契约层：DeviceState/DeviceEvent/Command/ToolExecutionResult 往返与严格性（非法枚举、未知字段、负 seq、from==to 等拒绝）；
- 最小闭环：AUTO 冲突、REMOTE 执行+回读、幂等重放、延迟>5s→UNKNOWN、离线、Gateway 本地决策（提议→授权→执行→回读；AUTO 不越权）；
- 集成验证：页面轮询 snapshot → 命令 → WS 订阅 → 传感器事件驱动决策 → 授权/拒绝 → 回读 → 离线防护（与 harmony/index.ets 冻结的字段逐一比对）。

证据（模拟层，E1/E2，非实体闭环）见 [`tests/evidence/roundtrip-e2e.txt`](tests/evidence/roundtrip-e2e.txt)
与 [`tests/evidence/integration.txt`](tests/evidence/integration.txt)。

## 北向 API（与 harmony/index.ets 冻结一致）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/devices/{id}/snapshot` | DeviceSnapshot（契约 §15.1） |
| POST | `/api/v1/devices/{id}/commands` | Command → ToolExecutionResult（契约 §16） |
| POST | `/api/v1/autonomy/confirm` | `{request_id, approved}` 授权自治执行 |
| WS | `/api/v1/devices/{id}/events` | DeviceEvent / autonomy_request 推送 |

## 目录

```text
gateway/
├─ gateway.js        唯一公共入口
├─ DESIGN.md         传输边界设计（冻结中）
├─ README.md         本文件
├─ internal/
│  ├─ contract.js        Device Contract 数据模型（严格解析/序列化）
│  ├─ simulated_source.js  模拟 WS63 数据源（AUTO/REMOTE/幂等/超时/离线）
│  ├─ command_ledger.js    request_id 台账（超时→UNKNOWN）
│  ├─ decision.js          Gateway 本地规则（最小闭环兜底，标注 gateway_local_rule）
│  ├─ translator.js        南向⇄北向映射（IoTDA 物模型映射预留）
│  └─ http_server.js       REST + WS（零依赖实现）
├─ tests/
│  ├─ harness.js          单进程测试框架
│  ├─ contract.test.js    契约层测试
│  ├─ roundtrip.test.js   最小闭环测试
│  ├─ run.js              测试入口
│  └─ evidence/           验证证据（纯文本，无凭据）
└─ .gitignore 中忽略 node_modules（接入 IoTDA 后 npm install mqtt）
```

## 配置与凭据边界

- 运行配置与真实 IoTDA 凭据只放 `.local/`（如 `.local/gateway.json`、`.local/gateway-iotda.json`），**不提交**；
- 无凭据时默认启动模拟源，任何环境可复现闭环；
- 真实接入（`--source iotda`）需完成 `internal/iotda_source.js`：动态密码（timestamp 为 HMAC key、device secret 为 message）、
  `power⇄brightness` 物模型映射（NOTES.md §契约适配边界，未实测，标 UNKNOWN）。
