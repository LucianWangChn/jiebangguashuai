# Agent Web 控制台（UI 设计原型 + 本机调试入口）

> 本目录是 Harmony 页面（`harmony/entry/src/main/ets/pages/index.ets`）的 **Web 设计原型**，
> 用于快速迭代 UI，**不是正式产品路径**。正式主链路仍是
> `OpenHarmony (HAP) ↔ Product Agent 四接口 ↔ Gateway ↔ IoTDA/设备`。

- `index.html` —— 单文件 HTML/Tailwind/JS 横屏仪表盘，逻辑与
  `book/contracts/openharmony-agent-service-contract.md` v0.1-draft1 一致
  （四接口、授权门、NEEDS_INPUT、UNKNOWN 回读、诚实性声明）。演示模式开箱即用；
  真实模式经本机 CORS 代理，地址/token 可用 URL 参数直达：
  `index.html?base=http://127.0.0.1:8791&token=<agent token>&demo=0`
- `cors_proxy.py` —— 仅绑 `127.0.0.1` 的本地转发代理：给浏览器请求注入
  `Access-Control-Allow-*` 后转发到 Product Agent。不加任何业务逻辑。
  用法：`python cors_proxy.py --listen-port 8791 --upstream http://127.0.0.1:8790`
- `start-web-real.ps1` —— 一键拉起 fixture Gateway → Product Agent（8790）→ CORS 代理（8791），
  并打印带 token 的页面 URL；token 读取 `.local/agent-web-token.txt`（gitignored，不回显）。

真实模式运行前提：Product Agent 已用 `JBG_AGENT_API_TOKEN`（与 `GATEWAY_API_TOKEN` 不同）启动；
部署 Token 只存 `.local/`，不入库、不上 GitHub。
