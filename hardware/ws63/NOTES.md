# WS63 实测记录与复盘

> 更新日期：2026-08-21。这里只保留会影响后续开发的结论，不保存逐轮聊天或原始日志。

## 当前结论

- A01 在本机识别为 `USB-SERIAL CH340K (COM3)`。
- YOCC 基线曾完成 Build → 用户确认 → BurnTool → RESET → `YOCC_BOOT`，达到 E2。
- smart-light 混合包曾输出 `SMART_LIGHT_BOOT`，并观察到红、绿、蓝、自检后白灯和熄灭。
- 该包同时残留 YOCC 任务，存在 ADC2/GPIO9 资源冲突，不能作为独立 smart-light 验收。
- 修正后的固件已经通过构建和 map 隔离校验，只含 `smart_light_smoke.c.obj`，但尚未重新烧录。
- 修正包 SHA-256：`3504066303f333b79f8b3f729b75ad3bde33556916084770d8b2c6cdf519c791`。
- 最后一次资源统计：SRAM 33.55%，PROGRAM 54.85%。

因此当前状态是：独立固件 E1 已验证，PIR/光敏/RGB 实体闭环仍为 `PARTIAL`。

## 必须保留的经验

### 不要根据对话沉默判断烧录未运行

原生 BurnTool 输出可能被命令通道缓冲。流程会写入阶段状态和持续增长的 `flash.log`；长任务应使用 `workflow.ps1 -Action Watch` 监督。

### 烧录需要两次 RESET

下载前 RESET 用于进入下载流程；烧录后 RESET 用于启动新应用。此前 `serial.log` 为 0 字节的原因是缺少第二次可见提醒。现在串口先打开，再弹出复位提醒。

### 配置关闭不等于旧对象消失

实测出现 Kconfig 和 `build.ninja` 已关闭 YOCC，但 `libsamples.a` 仍保留 `yocc_sensor_demo.c.obj`。只检查“新字符串存在”不够，还必须检查“禁止对象不存在”。构建流程已经固化归档重建和 map 双向校验。

### 监督信息不能阻断主流程

`latest-run.json` 曾因短暂文件占用让已成功的 Preflight 失败。现在每轮目录中的 `state.json` 是权威记录；便利指针写入失败只告警。

### 文档语义必须服从实测

旧示例代码与指导材料对光敏高低语义有冲突。当前默认采用“高电平表示亮”，但 PIR 与光敏四状态矩阵仍需用隔离包实测，不能从旧代码推断完成。

## 已知警告

- 启动日志曾出现 `Flash Init Fail! ret = 0x80001341` 后继续进入调度器，原因尚未确认。
- 板卡具体版本仍待贴纸或照片复核，因此暂未写入权威实体台账。
- CH340K 仅连接 TX/RX；DTR、RTS 及组合脉冲实测均不能触发 `POWER_ON_C` 复位。

## 下一验收门

1. 经新的 `YES` 确认烧录隔离包。
2. 串口只能出现 `SMART_LIGHT_BOOT/STATE`，不得出现 YOCC。
3. 验证 PIR 0/1 与明/暗四种组合，核对 LED 和串口。
4. 记录板号、固件哈希、串口日志及实体影像，形成 E4。
5. 再接入网关、产品 Agent、状态回读和 OpenHarmony，推进 E5。
