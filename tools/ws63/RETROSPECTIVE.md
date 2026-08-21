# 2026-08-21 WS63 首轮实板开发复盘

## 结论

本轮建立了仓库源码 → SDK overlay → 构建 → 固件身份检查 → 用户确认 → BurnTool → 人工复位 → 串口标志 → 证据目录的开发内环。YOCC 基线曾取得 `FLASH_SUCCESS_AND_READY`；smart-light 代码完成构建，并在实板观察到红、绿、蓝自检和 `SMART_LIGHT_BOOT`。

但当前板上运行的 smart-light 包同时残留 YOCC 任务，存在 ADC2/GPIO9 资源冲突。随后生成的隔离包已经通过 E1 构建和 map 校验，但尚未再次烧入，因此 PIR + 光敏 + RGB 最小闭环仍是 `PARTIAL`，不能宣称完成。

## 问题与固化措施

### 烧录过程不可见

- 现象：对话侧长时间没有命令输出，曾误以为烧录未开始；BurnTool 实际正在下载。
- 原因：命令执行通道可能缓冲原生程序输出，不能把“暂无新消息”解释为“未运行”。
- 固化：每轮写入 `state.json`、`latest-run.json` 和持续增长的 `flash.log`；`FLASHING` 阶段必须读取日志监督，不能凭等待时间猜测。

### 烧录后没有串口日志

- 现象：所有镜像下载成功，但 `serial.log` 为 0 字节并返回 `FLASH_SUCCESS_BUT_NO_READY`。
- 原因：板卡烧录结束后未可靠自动启动应用；终端中的复位提醒用户不可见。第一次独立监听也因复位动作没有发生而超时。
- 固化：明确区分下载前和烧录后两次 RESET。第二次流程先打开串口，再弹出置顶提醒，避免先复位后监听造成启动日志丢失。

### 新 profile 混入旧固件对象

- 现象：配置文件显示 YOCC 已关闭，`build.ninja` 也只列 smart-light，但串口同时输出 `YOCC_BOOT/YOCC_DATA` 和 `SMART_LIGHT_BOOT/STATE`。
- 根因：增量生成的 `libsamples.a` 保留了旧成员；`ar` 更新新成员时没有自动删除已取消的 `yocc_sensor_demo.c.obj`。
- 风险：旧任务不仅污染日志，还让 YOCC ADC2 与光敏 GPIO9/ADC2 争用资源，实体行为不可作为纯 smart-light 验收。
- 固化：构建前精确删除生成的 `libsamples.a`；构建后检查链接 map 的 required/forbidden patterns。只看 ELF 中“包含新字符串”不够，还必须证明“不含禁止对象”。

### 监督文件反向影响主流程

- 现象：`latest-run.json` 被短暂占用，已完成的 Preflight 被辅助状态写入异常改判失败。
- 固化：每轮目录内 `state.json` 为权威；便利指针写入带重试，失败只告警，不影响烧录主结果。

### 资料与代码语义冲突

- 现象：旧 smart-light 配套代码把光敏高电平解释为暗，指导书说明高电平表示亮。
- 固化：新固件将极性做成 Kconfig，并按指导书默认 `HIGH_IS_BRIGHT=y`；最终语义必须通过遮挡/照明实测矩阵确认，不能只依赖任一份文字或旧代码。

## 已在本轮继续修复

- 构建时 `riscv32-linux-musl-size.exe` 原本未进入 PATH。包装器现从 SDK 自动发现该工具并加入本次构建的临时 PATH，代码尺寸统计已正常完成。
- Memory 不再只依赖终端滚动输出；`.mem` 报告会复制为构建证据中的 `memory-report.txt`。

## 仍保留的警告

- 启动日志出现 `Flash Init Fail! ret = 0x80001341` 后仍可进入调度器，原因未确认，应继续记录并调查。
- 板卡具体版本仍待贴纸或照片复核，A01 尚未写入权威实体台账。

## 后续完成门

1. 烧录已通过 map 隔离校验的新包，串口只能出现 `SMART_LIGHT_BOOT/STATE`，不得出现 YOCC。
2. 实测 PIR 0/1、明/暗四种组合，核对 LED 与串口状态，记录极性。
3. 形成带板号、固件 SHA-256、串口日志和实体影像的 E4 证据。
4. 再接入网关/星闪、产品 Agent、回读和 OpenHarmony，推进 Phase 1 的 E5 闭环。
