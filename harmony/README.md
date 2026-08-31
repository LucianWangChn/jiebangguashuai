# Harmony / OpenHarmony Product Agent Client

本目录现在是可独立执行 ArkTS 类型检查并生成 unsigned HAP 的 Stage 工程。正式产品边界固定为：

```text
Harmony / OpenHarmony 应用 ↔ Product Agent ↔ Gateway ↔ IoTDA/设备
```

应用只调用 Product Agent HTTP MVP：

- `POST /api/v1/requests`
- `POST /api/v1/authorizations`
- `GET /api/v1/tasks?request_id=...`
- `GET /api/v1/snapshot?device_id=...`

页面不会配置或调用 Gateway、IoTDA、MQTT，也不会构造设备 Command JSON。MVP 不使用事件长连接；任务恢复和状态更新均通过轮询完成。

远端 Agent 可以保留显式启用的 relay 作为开发者诊断兼容，但正式页面不发现、不配置、
也不调用该 relay。诊断 relay 不能替代 Product Agent 的请求、授权、任务和快照四接口，
其结果也不能作为产品页面或实体闭环证据。

AUTO/REMOTE 模式按钮提交 Product Agent 已注册的精确自然语言意图 `将灯光控制模式切换为 AUTO|REMOTE`，随后仍走授权、Task 与回读流程。Harmony 不解析该意图为底层动作，也不拼接设备 Command。

页面另提供自由文本「对话 / 指令」输入卡片：任意自然语言经同一四接口提交（如「开灯」「屋里有点暗」「灯开了吗」「不要开灯」），实体动作仍需授权确认，否定句/歧义表达由 Product Agent 如实返回 `NEEDS_INPUT`，疑问句只读快照，页面不做本地意图解析。

页面采用按钮导航：首页只有状态栏、两个功能入口按钮（「对话」点击进入对话界面；「环境」点击查看环境状态）和灯光控制卡片；对话界面负责自由文本输入与事件日志，环境状态界面负责有人/无人、环境亮暗与温湿度只读展示。窗口宽度 ≥ 600vp（平板/横屏）时环境状态界面的传感器与温湿度卡片双列并排，手机竖屏保持单列；断点由 `@ohos.mediaquery` 动态监听，旋转窗口即时切换。

## 本机构建

在仓库根目录运行：

```powershell
.\harmony\build.ps1 -Clean
```

构建脚本会发现本机 DevEco Studio，显式使用其 bundled Node、JBR、Hvigor 与 SDK，不依赖 PATH 中的系统 Node/Java。当前机器最后一次验证使用：

- DevEco Studio `6.1.1`
- Hvigor `6.24.4`
- HarmonyOS SDK `6.1.1.125 / API 24`
- `TYPE CHECK SUCCESSFUL`
- `BUILD SUCCESSFUL`
- 产物 `harmony/entry/build/default/outputs/default/entry-default-unsigned.hap`

脚本同时使用 DevEco bundled `ohpm` 按 `oh-package-lock.json5` 执行 `install --all`，
避免依赖版本随机器缓存漂移。可通过 `DEVECO_STUDIO_HOME` 或兼容的 `DEVECO_HOME`
显式指定 DevEco 根目录；脚本结束时会恢复调用者原有的 SDK、JBR、Node 与 PATH 环境。
如果 Hvigor 对包含非 ASCII 字符的工程路径报告 `00306003 Specification Limit Violation`，
应在纯 ASCII 路径的受控副本中执行同一构建，并保留该次源码与产物证据。

`build.ps1` 会在每次运行结束时输出该次 HAP 的实际 SHA-256。该哈希只标识同一次
构建中被保存的具体 artifact；HAP 容器包含打包元数据，当前没有可复现构建证明，
因此历史 SHA 不应被当作源码版本或跨构建 golden hash。需要验收可复现性时，必须保留
两份实际 HAP 并逐条目比较内容与 ZIP 元数据；缺少双 artifact 时结论应为
`REPRODUCIBILITY_NOT_PROVEN`。

本机安装的是 DevEco bundled HarmonyOS SDK，因此这份结果证明当前 ArkTS 源码和 HAP 工程可由该工具链编译；它不证明任意 OpenHarmony 发行版或目标设备版本都兼容。目标设备 SDK/API 确认后仍需重新构建和安装验证。

当前没有签名配置，产物为 unsigned HAP。该结果是 E1 软件构建证据，不证明签名、安装、真机网络、Product Agent 互操作或实体闭环。

## 部署配置

`EntryAbility` 只接受受控启动 `Want.parameters` 中的以下键，并在页面加载前注入 `AppStorage`：

```text
jbg.productAgent.baseUrl
jbg.productAgent.apiToken
jbg.productAgent.principal
jbg.productAgent.lightingDeviceId
jbg.productAgent.environmentDeviceId
```

其中 `baseUrl` 与 `apiToken` 没有源码默认值；缺失时页面 fail closed 并显示部署配置错误。Token 必须由受控部署配置或安全存储在运行时注入，不得写入仓库、日志或截图。这里的 Token 是 Product Agent API Token，不是 Gateway Token。

真机不能把电脑上的 Product Agent 当作设备自身的环回服务。部署地址必须是设备可达的 Agent 地址。`module.json5` 已声明 `ohos.permission.INTERNET`；仓库没有为方便调试而全局放开明文流量，正式演示应使用 HTTPS，或在明确目标环境后增加最小范围的网络安全配置。

## 快照分流

- `profile=lighting` 必须同时为 `schema_version=0.1-rc1`；
- `profile=environment` 必须同时为 `schema_version=0.2-env-draft1`；
- 环境节点当前只读，温度范围为 `-40..125 °C`，湿度范围为 `0..100 %RH`；
- Product Agent 拒绝陈旧快照时，页面不会把旧值当作当前事实。

## 不确定 POST 与幂等恢复

- 明确 HTTP 4xx 视为 Product Agent 确定拒绝；
- HTTP 5xx、超时、网络错误或成功响应解析失败，都不能证明 POST 未到达；
- 上述不确定情况只查询原 `request_id`，不会创建替代 ID；
- 页面把活动任务的 `request_id + device_id` 作为同一身份绑定持久化；
- 授权结果不确定且 Task 仍为 `PENDING_AUTHORIZATION` 时，只允许幂等重试上一次决定。

## 边界测试

```powershell
python -B -m unittest discover -s .\harmony\tests -v
```

静态测试与 HAP 构建共同证明源码、工程元数据、请求形状、部署注入边界和环境 Schema 分流达到 E1。没有执行的签名、安装、真机和实体项目仍必须报告 `NOT_RUN`。
