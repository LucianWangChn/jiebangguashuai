# Harmony ArkTS build is the type boundary

## Symptom

Harmony 页面通过了仓库内的静态边界测试，但第一次真实 Hvigor 构建仍失败。编译器分别拒绝了 SDK 中不存在的 `CustomDialogController.isOpen()`、接口中的内联对象类型、没有显式类型承接的嵌套对象字面量，以及依赖结构化类型兼容的 Promise reject 参数。

## Root cause

文本检查只能确认路由、字段和禁止依赖是否出现，不能执行 ArkTS 的 SDK 符号解析与名义类型规则。ArkTS 编译边界比 TypeScript 风格源码检查更严格；同时，DevEco 安装中的 SDK、Hvigor、bundled Node/JBR 与 `runtimeOS` 选择必须一致，PATH 中的系统 Node/Java 不是等价构建环境。

## Resolution

1. 把根工程、AppScope、entry module、EntryAbility、资源、页面路由和 INTERNET 权限完整放入仓库。
2. 通过仓库内 `harmony/build.ps1` 发现 DevEco Studio，并在单个构建进程中显式使用 bundled Node、JBR、Hvigor 与 SDK。
3. 对 SDK 不存在的方法使用已声明且幂等的 API；对嵌套状态对象声明独立 interface，并通过显式类型的中间变量构造。
4. 保留静态边界测试，但把真实 `assembleHap`、HAP 产物和该次构建日志中的 SHA-256 作为独立 E1 构建门。
5. 构建通过后仍将签名、安装、真机网络、Agent 互操作和实体闭环标记为 `NOT_RUN`。
6. SHA-256 只绑定同一次构建中实际保存的 HAP；历史 SHA 不同本身不是失败，也不能替代源码、工具链、签名状态和构建日志。只有验收目标明确要求 reproducible build 时，才保留两份 HAP 并逐条目比较内容与 ZIP 元数据。

## Verification

- `python -B -m unittest discover -s harmony/tests -v`：12 项边界测试通过。
- `harmony/build.ps1 -Clean`：Hvigor type check 与 `assembleHap` 通过，生成 unsigned HAP。
- 构建包装器输出的 SHA 与同一运行产生的 HAP 实际哈希一致；每轮在独立证据目录保存日志和 artifact identity。
- HAP ZIP 条目头包含打包时间，足以使 raw SHA 跨构建漂移；由于旧 HAP 未保留，除时间戳外是否还有条目内容差异为 `NOT_PROVEN`，当前不声明可复现构建。

## Applicability boundary

该经验适用于 ArkTS/Harmony 工程的新增或修改，尤其是从单文件草案升级为可构建工程时。它不能证明目标设备 API 兼容、签名安装或真实运行，也不能替代 Product Agent、Gateway、云端和实体设备证据。
