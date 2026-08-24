# WS63 Windows PowerShell JSON and native stderr compatibility

## Scope

本事件只涉及 Windows 上 WS63 构建包装器在 Windows PowerShell 5.1 与 PowerShell 7 之间的兼容性。它不是设备、云端、串口或能力事实，不包含凭据、本机绝对路径、原始日志或实体操作证据。

## Symptom

第一处失败发生在读取合法的无 BOM UTF-8 `hardware/ws63/config/device.json` 时。文件包含中文字段；Windows PowerShell 5.1 的默认 `Get-Content` 按本地代码页解释字节，产生乱码，并使后续 `ConvertFrom-Json` 报 `Unterminated string`。相同文件在显式 `-Encoding UTF8` 后可以正确解析。

编码修复使流程进入原生 SDK 构建后，又出现第二处宿主差异：SDK 会把部分正常 CMake 进度写到 stderr。Windows PowerShell 5.1 在 `2>&1` 下把这些行包装为 `NativeCommandError`；如果脚本全局使用 `$ErrorActionPreference = "Stop"`，包装器会在原生进程尚未返回退出码前提前终止。

## Root cause

两处失败都来自把 PowerShell 宿主的隐式默认值当成了工程契约：

- Windows PowerShell 5.1 对无 BOM 文本的默认读取编码可能是本地代码页，而 PowerShell 7 默认使用 UTF-8；
- Windows PowerShell 5.1 会把原生 stderr 合流结果包装为 PowerShell `ErrorRecord`，stderr 的存在不等于原生进程失败。

因此，结构化文件编码和原生进程成功判据都必须在包装器中显式声明。

## Resolution

1. 仓库约定或工具生成的 JSON 使用 `Get-Content -Raw -Encoding UTF8 | ConvertFrom-Json`；使用 .NET 读取仓库文本时也显式传入 UTF-8。
2. 回归 fixture 必须是无 BOM UTF-8，并包含非 ASCII 字段；同一 fixture 分别由 Windows PowerShell 5.1、PowerShell 7 和复制后的公共 Build workflow 读取。
3. 只在原生 SDK 进程的最小作用域内让 stderr `ErrorRecord` 保持非终止，随后在 `finally` 中恢复原 `$ErrorActionPreference`。
4. 原生工具是否成功以立即保存的 `$LASTEXITCODE` 为首要判据，并继续执行固件时间、SHA-256、Memory 和链接 map 后置守卫。stderr 继续进入诊断输出，不能被静默丢弃。

## Verification

- `hardware/ws63/tests/utf8-json-input.ps1` 会静态拒绝未显式 UTF-8 的生产 JSON 读取，并动态验证无 BOM 中文 fixture 在 Windows PowerShell 5.1、PowerShell 7 和公共 Build workflow 中保持一致。
- `hardware/ws63/internal/build.ps1` 对设备配置和 map JSON 显式使用 UTF-8；原生构建调用在局部恢复点前保存 `$LASTEXITCODE`。
- 修复后的 Windows PowerShell 5.1 clean build 能越过 JSON 解析和正常 stderr 进度，最终仍需由退出码及链接 map 守卫共同给出 `BUILD_SUCCESS`。

## Applicability boundary

- 仅在输入已有 UTF-8 契约时使用本结论；编码未知的外部工具日志应保留其来源编码策略。
- stderr 可能包含真实诊断。只有退出码为零且所有后置产物校验通过时才能成功；本结论不能把非零退出码降级为警告。
- 其他 PowerShell、Windows 或 WS63 SDK 版本需要重新运行跨宿主回归。
- 该经验不授予云端、串口、烧录、RESET 或其他 R3/R4 权限。
