# 《揭榜挂帅》：项目开发总纲

> 面向本项目开发期间使用的 Codex、其他开发 Harness、两名参赛开发者及评审者。

**文档状态：DRAFT v0.1（方向基线）**  
**最后更新：2026-08-21**

## 一句话说明

这不是产品 Agent 的系统提示词，而是**开发产品 Agent 的工程总纲和单一事实入口**。它约束开发工作不偏离比赛目标，同时明确要求产品 Agent 保留充分的分析、规划、工具选择、反思和重规划能力。

## 核心定位

本项目构建一个长期运行在真实智能空间中的端云协同自主 Agent。它既能接受用户对具体设备的明确指令，也能理解不完整需求，并在授权范围内依据真实环境事件主动调节设备；当出现新需求或工程故障时，它还能在人机协同下借助 CodeArts 修改、构建、部署和验证自身的 AIoT 能力。

**AIoT 是产品 Agent 的重要能力域，但不是产品 Agent 的全部。**

## 最高约束

1. 比赛能力全部落在真实开发板、真实传感器、真实执行器、真实通信链路和真实云服务上。
2. 软件模拟、设备孪生程序、固定假数据和 UI 动画不得作为比赛功能完成证据。
3. 产品 Agent 同时支持用户指令、需求理解、自主环境管理和工程能力演化。
4. 用户明确指定目标和参数时，产品 Agent 必须忠实执行，不得擅自扩大或替换目标。
5. “代码写完”“API 受理”“云端显示在线”均不等于功能完成；核心能力必须经过实体行为和状态回读验证。
6. 本书严格约束开发目标、事实来源、公共契约、安全边界和完成定义，但不把产品 Agent 降级为固定提示词或僵化流程机。

## 阅读顺序

1. [00_使用说明与两类Agent边界.md](00_使用说明与两类Agent边界.md)
2. [01_项目宪章.md](01_项目宪章.md)
3. [02_产品Agent定义.md](02_产品Agent定义.md)
4. [03_比赛场景与成功标准.md](03_比赛场景与成功标准.md)
5. [04_总体架构.md](04_总体架构.md)
6. [05_真实硬件原则.md](05_真实硬件原则.md)
7. [06_System_Model规范.md](06_System_Model规范.md)
8. [07_产品Agent智能原则.md](07_产品Agent智能原则.md)
9. [08_权限安全与验证.md](08_权限安全与验证.md)
10. [09_开发Harness协作规约.md](09_开发Harness协作规约.md)
11. [10_任务变更与发布.md](10_任务变更与发布.md)
12. [11_硬件在环与证据.md](11_硬件在环与证据.md)
13. [12_实施路线图.md](12_实施路线图.md)
14. [13_文档治理.md](13_文档治理.md)
15. [14_术语表.md](14_术语表.md)
16. [15_Agent_Kernel与Context_Planning.md](15_Agent_Kernel与Context_Planning.md)
17. [16_Tool_Skill与CodeArtsAdapter契约.md](16_Tool_Skill与CodeArtsAdapter契约.md)
18. [17_Memory_Event_Replanner规范.md](17_Memory_Event_Replanner规范.md)
19. [18_WS63_Phase1阶段状态.md](18_WS63_Phase1阶段状态.md)
20. [CURRENT_STATE.md](CURRENT_STATE.md)

## 事实文件

- [model/system-model.yaml](model/system-model.yaml)：系统对象与跨层关系；
- [model/physical-devices.yaml](model/physical-devices.yaml)：真实板卡和器件台账；
- [model/capabilities.yaml](model/capabilities.yaml)：能力—设备—代码—验证映射；
- [model/repository-map.yaml](model/repository-map.yaml)：仓库和模块地图；
- [model/ownership.yaml](model/ownership.yaml)：两人主责与任务占用。

这些文件已经完成一轮工作区审计，但真实板卡编号、器件型号、接线、端口绑定和比赛闭环证据仍须随实物进展持续补齐。`UNKNOWN` 不是缺陷掩盖，而是明确表示尚未确认；禁止让 AI 按经验补写硬件事实。

## 规范级别

- **MUST / 必须**：不可违反的项目或安全边界；
- **SHOULD / 应当**：默认最佳实践，有证据和理由时可偏离；
- **MAY / 可以**：自主选择空间；
- **CURRENT**：已核验的当前事实；
- **PARTIAL**：已存在但未形成完整闭环；
- **TARGET**：目标设计，尚未证明完成；
- **UNKNOWN**：尚未核验；
- **DEPRECATED**：旧方向或待退出能力。

## 当前特别声明

根目录旧文档仍含“30 台云端设备孪生”“像素小屋”等旧叙事。按照老师“不要仿真，全部真材实料上开发板实体”的要求，这些内容已不再构成比赛主线或验收依据。代码可在完成依赖审计后复用，但不得据此宣称实体能力已经完成。
