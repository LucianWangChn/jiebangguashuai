# 18 WS63 Phase 1 阶段状态

> 状态日期：2026-08-21。本文只记录本轮有证据支持的完成度，不用 Build、Flash 或串口单项成功替代比赛闭环。

## 1. 对齐比赛目标

本轮直接服务于：

- **Phase 1 最小实体纵向闭环**：先建立一个真实输入（PIR/光敏）和一个真实执行（RGB LED）；
- **Phase 4 工程演化基础设施**：形成构建、产物、烧录、串口验证和证据归档工具；
- **英雄场景一 C**：为“真实 PIR/光照事件触发自动灯”准备端侧最小能力；
- **英雄场景三**：验证“新增人体感应自动灯能力”的代码、构建、授权烧录和实板验证路径。

这不代表 Phase 1 或英雄场景已经完成。网关/中枢、用户精确指令、产品 Agent、真实通信回读、IoTDA/OpenHarmony 和 E5 证据均未形成。

## 2. 完成度

| 项目 | 状态 | 已有实现/证据 | 仍缺内容 |
|---|---|---|---|
| 可移植开发环境 | `CURRENT_VERIFIED` | 本机配置模板、生成器、Doctor 和统一工作流入口 | 在第二台机器/干净检出上复测 |
| WS63 构建 | `E1 VERIFIED` | 当前 profile 构建、链接、签名、打包成功；有 SHA-256 和独立 Memory 报告 | 在第二台机器复现并建立资源阈值策略 |
| 旧对象隔离 | `E1 VERIFIED` | 构建前重建 `libsamples.a`；map required/forbidden 校验和回归测试 | 扩展到未来其他互斥实验 |
| 烧录链路 | `E2 VERIFIED`（YOCC 基线） | A01/COM3、用户 `YES`、BurnTool 成功、`YOCC_BOOT` | 用隔离 smart-light 新包重新取得 E2 |
| smart-light 启动 | `PARTIAL` | 混合包中捕获 `SMART_LIGHT_BOOT`，实物观察 RGB 自检 | 当前包混有 YOCC，不能作为独立固件验收 |
| PIR/光敏/RGB 闭环 | `PARTIAL` | 固件实现去抖、状态日志和 `PIR && dark` 控灯 | 隔离包烧录、四状态矩阵、极性确认、实体证据 |
| OLED | `TARGET` | 指导书和配套实验可复用 | 最小闭环稳定后集成，不在本轮范围 |
| 星闪/网关/云/OpenHarmony | `TARGET/UNKNOWN` | 本轮未验证 | 建立真实链路、状态回读和 UI 展示 |
| 产品 Agent/CodeArts 能力演化 | `PARTIAL` | 工程工具契约和仓库产物已形成 | 当前 CodeArts 写入、Agent 规划、跨层部署与验证闭环 |

## 3. 实现结构

```text
firmware/ws63/samples/smart_light_smoke/   仓库权威固件源码
tools/ws63/                                环境、overlay、构建编排、隔离校验
tools/hil/                                 确认、双 RESET、BurnTool、串口与证据
tools/hil/devices/                         板卡/实验配置，不含机器绝对路径
tests/                                     无硬件回归测试
evidence/                                  本机运行证据，默认不提交
```

端侧协议：

```text
SMART_LIGHT_BOOT,v0.1.0,...
SMART_LIGHT_STATE,pir=<0|1>,bright=<0|1>,light_on=<0|1>
```

## 4. 下一开发顺序

1. 烧录 SHA-256 已确认且 map 中无 YOCC 的 smart-light 包。
2. 完成 PIR/明暗四状态矩阵和实体 LED 对照，形成 E4。
3. 修正实测发现的极性或接线配置，再进行 30 分钟稳定性测试。
4. 接入 OLED 作为本地状态显示，但不替代串口/独立回读证据。
5. 接入星闪网关或中枢，建立命令和状态回读。
6. 接入产品 Agent、IoTDA/OpenHarmony，完成用户/事件到实体再回读的 E5。
