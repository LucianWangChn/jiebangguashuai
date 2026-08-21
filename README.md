# 揭榜挂帅

本目录将作为“揭榜挂帅”项目的 GitHub 仓库根目录。

## 当前内容

- [`book/`](book/)：项目开发总纲（供 Codex、其他开发 Harness 和两名开发者使用）。

后续产品源码、硬件工程、部署工具、测试证据等应作为与 `book/` 并列的仓库组成部分逐步迁入；在迁移方案确认前，不擅自移动现有项目代码。

## 通用工程工具

- [`tools/hil/`](tools/hil/)：WS63 半自动烧录、串口启动验证与证据归档工具。
- [`firmware/ws63/samples/`](firmware/ws63/samples/)：可审查、可同步到 SDK 的 WS63 比赛固件样例源。
- [`tools/ws63/`](tools/ws63/)：WS63 样例 overlay 安装与配置工具。
- [`tools/ws63/README.md`](tools/ws63/README.md)：从新检出开始的统一构建、烧录和验证工作流。
- [`book/18_WS63_Phase1阶段状态.md`](book/18_WS63_Phase1阶段状态.md)：本轮产物与比赛 Phase 1/英雄场景的完成度映射。
- [`book/13_通用工程产物管理.md`](book/13_通用工程产物管理.md)：可复用新增产物的入库与说明约定。
