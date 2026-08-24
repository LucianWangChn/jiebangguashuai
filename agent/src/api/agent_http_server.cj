// agent_http_server.cj —— Agent HTTP API（agent.api 包）
//
// 目标：为本机协议兼容和排障保留一条诊断 HTTP relay，使诊断客户端无需直接
// 依赖 Gateway 的 /v1 传输细节。正式 Harmony 页面不使用这组端点，而是通过
// Product Agent 的 requests / authorizations / tasks / snapshot 四接口访问：
//
//   本机诊断客户端  --HTTP/SSE-->  diagnostic relay  --stdx-->  正式 Gateway
//
// 诊断端点：
//   GET  /health                                        → 运行状态 + 上游可达性
//   GET  /api/v1/devices/{device_id}/snapshot           → DeviceSnapshot JSON
//   POST /api/v1/devices/{device_id}/commands           → Command JSON → ToolExecutionResult JSON
//   GET  /api/v1/devices/{device_id}/events             → SSE：转发 Gateway DeviceEvent
//   POST /api/v1/autonomy/confirm                       → 501（正式自治链未建立，诚实返回）
//
// 安全边界：
//   - CLI 默认拒绝启动；显式启用后仍强制绑定 127.0.0.1，拒绝局域网地址。
//   - 当前没有请求级 Token、主体绑定和独立授权门，不得作为正式产品入口。
//   - 命令端点只转发到当前 RealGatewayAdapter 已封装的 Tool 语义
//     （request_id 幂等、ACK + 影子回读、UNKNOWN 保守映射），不额外拼接 Gateway 细节；
//     请求体 device_id 必须与配置的设备一致，否则拒绝。
//   - 事件端点是共享订阅：整个服务只订阅一次 Gateway 事件流，再 fan-out 给所有
//     SSE 客户端。RealGatewayAdapter.subscribeEvents 是单订阅语义，若每个连接都
//     单独订阅，第二个客户端会顶掉第一个的事件流。
//   - 事件端点只推送冻结契约 DeviceEvent，不推送状态心跳。
//
// 依赖：agent.adapter / agent.contract / agent.internal / stdx.net.http

package agent.api

import agent.contract.*
import agent.adapter.*
import agent.internal.*
import std.collection.*
import std.sync.*
import std.time.*
import std.convert.*
import std.io.*
import stdx.net.http.*

/// SSE 事件帧：只推送契约 DeviceEvent（id 可选，Harmony 端按 event/data 解析）。
private func sseFrame(event: DeviceEvent): String {
    let name = event.name()
    return "event: ${name}\ndata: ${event.toJson()}\n\n"
}

/// 简单 JSON 响应辅助。
private func jsonResponse(context: HttpContext, statusCode: UInt16, body: String): Unit {
    context.responseBuilder.header("Content-Type", "application/json")
    context.responseBuilder.header("Access-Control-Allow-Origin", "*")
    context.responseBuilder.status(statusCode)
    context.responseBuilder.body(body)
}

/// 单个 SSE 客户端：writer + 活跃状态。闭包不能捕获可变局部变量，用对象承载。
private class SseClient {
    public let id: Int64
    public let writer: HttpResponseWriter
    public var keepGoing: Bool = true
    public let writeMutex: Mutex = Mutex()

    public init(id: Int64, writer: HttpResponseWriter) {
        this.id = id
        this.writer = writer
    }
}

/// 本机诊断 relay。持有 DeviceAdapter（正式 Gateway 适配器）与目标设备。
public class AgentHttpApiServer {
    private let adapter: DeviceAdapter
    private let deviceId: String
    private let server: Server

    // 共享 SSE 订阅：同一时刻最多一个 Gateway 订阅，事件 fan-out 到所有客户端。
    private let sseMutex: Mutex = Mutex()
    private var sseClients: ArrayList<SseClient> = ArrayList<SseClient>()
    private var sharedSubscriptionActive: Bool = false
    private var nextClientId: Int64 = 0

    public init(
        adapter: DeviceAdapter,
        deviceId: String,
        host!: String = "127.0.0.1",
        port!: UInt16 = 8080
    ) {
        this.adapter = adapter
        this.deviceId = deviceId
        this.server = ServerBuilder().addr(host).port(port).build()
        registerRoutes()
    }

    /// 启动服务（阻塞）。调用方应放入后台线程（spawn）。
    public func serve(): Unit {
        server.serve()
    }

    private func registerRoutes(): Unit {
        server.distributor.register("/health", FuncHandler({ context => handleHealth(context) }))
        server.distributor.register(
            "/api/v1/devices/${deviceId}/snapshot",
            FuncHandler({ context => handleSnapshot(context) })
        )
        server.distributor.register(
            "/api/v1/devices/${deviceId}/commands",
            FuncHandler({ context => handleCommand(context) })
        )
        server.distributor.register(
            "/api/v1/devices/${deviceId}/events",
            FuncHandler({ context => handleEvents(context) })
        )
        server.distributor.register(
            "/api/v1/autonomy/confirm",
            FuncHandler({ context => handleAutonomyConfirm(context) })
        )
    }

    /// GET /health —— Agent API 自身状态 + 上游 Gateway 可达性（只读探测）。
    private func handleHealth(context: HttpContext): Unit {
        var ok = true
        var upstream = "reachable"
        try {
            let _ = adapter.getState(deviceId)
        } catch (_: Exception) {
            ok = false
            upstream = "unreachable"
        }
        let body =
            "{\"ok\":${ok},\"agent\":{\"api\":\"agent-http-api\",\"device_id\":\"${deviceId}\"}," +
            "\"upstream\":\"${upstream}\"}"
        jsonResponse(context, if (ok) { 200 } else { 503 }, body)
    }

    /// GET /api/v1/devices/{device_id}/snapshot —— 只读转发 Gateway 快照。
    private func handleSnapshot(context: HttpContext): Unit {
        if (context.request.method != "GET") {
            jsonResponse(context, 405, "{\"error\":\"method not allowed\"}")
            return
        }
        try {
            let snapshot = adapter.getState(deviceId)
            jsonResponse(context, 200, snapshot.toJson())
        } catch (e: Exception) {
            jsonResponse(context, 502, "{\"error\":\"${e.message}\"}")
        }
    }

    /// POST /api/v1/devices/{device_id}/commands —— 结构化命令 → Tool 语义 → ToolExecutionResult。
    /// 请求体中的 device_id 必须与配置的设备一致；不一致直接拒绝，不向异设备转发。
    private func handleCommand(context: HttpContext): Unit {
        if (context.request.method != "POST") {
            jsonResponse(context, 405, "{\"error\":\"method not allowed\"}")
            return
        }
        let body = readBody(context)
        if (body.isEmpty()) {
            jsonResponse(context, 400, "{\"error\":\"empty command body\"}")
            return
        }
        try {
            let command = Command.fromJson(body)
            let requestedDevice = match (command) {
                case Command.SetLight(c) => c.device_id
                case Command.SetControlMode(c) => c.device_id
            }
            if (requestedDevice != deviceId) {
                jsonResponse(
                    context,
                    400,
                    "{\"error\":\"device_id mismatch: configured '${deviceId}', requested '${requestedDevice}'\"}"
                )
                return
            }
            let result = match (command) {
                case Command.SetLight(c) => adapter.setLight(c.device_id, c.power, c.request_id)
                case Command.SetControlMode(c) => adapter.setControlMode(c.device_id, c.mode, c.request_id)
            }
            jsonResponse(context, 200, result.toJson())
        } catch (e: Exception) {
            jsonResponse(context, 400, "{\"error\":\"${e.message}\"}")
        }
    }

    /// GET /api/v1/devices/{device_id}/events —— SSE：共享订阅 Gateway 事件并 fan-out。
    private func handleEvents(context: HttpContext): Unit {
        if (context.request.method != "GET") {
            jsonResponse(context, 405, "{\"error\":\"method not allowed\"}")
            return
        }
        // 先建立共享订阅；失败时在发出 SSE 头之前返回 502，避免无效响应头。
        try {
            ensureSharedSubscription()
        } catch (e: Exception) {
            jsonResponse(context, 502, "{\"error\":\"${e.message}\"}")
            return
        }
        // SSE 头：与正式 Gateway 一致。
        context.responseBuilder.header("Content-Type", "text/event-stream")
        context.responseBuilder.header("Cache-Control", "no-cache")
        context.responseBuilder.header("Connection", "keep-alive")
        context.responseBuilder.header("Transfer-Encoding", "chunked")
        context.responseBuilder.header("Access-Control-Allow-Origin", "*")
        context.responseBuilder.status(200)
        let writer = HttpResponseWriter(context)
        sseMutex.lock()
        try {
            nextClientId += 1
        } finally {
            sseMutex.unlock()
        }
        let clientId = nextClientId
        let client = SseClient(clientId, writer)
        // 注册本客户端到 fan-out 列表。
        sseMutex.lock()
        try {
            sseClients.add(client)
        } finally {
            sseMutex.unlock()
        }
        // 阻塞保持连接：心跳 + 客户端断开检测。
        while (client.keepGoing) {
            sleep(Duration.second * 15)
            if (client.keepGoing) {
                client.writeMutex.lock()
                try {
                    writer.write(": heartbeat\n\n".toArray())
                } catch (_: Exception) {
                    client.keepGoing = false
                } finally {
                    client.writeMutex.unlock()
                }
            }
        }
        // 客户端断开：从 fan-out 列表移除；无客户端时关闭共享订阅。
        var shouldCloseSubscription = false
        sseMutex.lock()
        try {
            var index = -1
            for (i in 0..sseClients.size) {
                if (sseClients[i].id == clientId) {
                    index = i
                    break
                }
            }
            if (index >= 0) {
                sseClients.remove(index..index + 1)
            }
            if (sseClients.size == 0 && sharedSubscriptionActive) {
                sharedSubscriptionActive = false
                shouldCloseSubscription = true
            }
        } finally {
            sseMutex.unlock()
        }
        if (shouldCloseSubscription) {
            try {
                adapter.unsubscribeEvents(deviceId)
            } catch (_: Exception) {
                ()
            }
        }
    }

    /// 确保 Gateway 事件共享订阅存在。回调把事件 fan-out 给所有 SSE 客户端。
    private func ensureSharedSubscription(): Unit {
        var needSubscribe = false
        sseMutex.lock()
        try {
            if (!sharedSubscriptionActive) {
                sharedSubscriptionActive = true
                needSubscribe = true
            }
        } finally {
            sseMutex.unlock()
        }
        if (!needSubscribe) {
            return
        }
        try {
            adapter.subscribeEvents(deviceId, { event: DeviceEvent =>
                // fan-out：复制客户端快照，避免持有锁时写 writer 阻塞其他连接。
                var snapshot = ArrayList<SseClient>()
                sseMutex.lock()
                try {
                    for (c in sseClients) {
                        snapshot.add(c)
                    }
                } finally {
                    sseMutex.unlock()
                }
                for (c in snapshot) {
                    if (c.keepGoing) {
                        c.writeMutex.lock()
                        try {
                            c.writer.write(sseFrame(event).toArray())
                        } catch (_: Exception) {
                            c.keepGoing = false
                        } finally {
                            c.writeMutex.unlock()
                        }
                    }
                }
            })
        } catch (e: Exception) {
            // 订阅失败：恢复标记，让后续连接可以重试。
            sseMutex.lock()
            try {
                sharedSubscriptionActive = false
            } finally {
                sseMutex.unlock()
            }
            throw e
        }
    }

    /// POST /api/v1/autonomy/confirm —— 正式自治链未建立，诚实返回 501。
    private func handleAutonomyConfirm(context: HttpContext): Unit {
        jsonResponse(
            context,
            501,
            "{\"error\":\"autonomy confirm is not supported yet; the formal autonomy chain is not established\"}"
        )
    }

    /// 读取请求体（POST body）。
    private func readBody(context: HttpContext): String {
        let lengthOpt = context.request.bodySize
        let length = match (lengthOpt) {
            case Some(value) => value
            case None => 0
        }
        if (length <= 0) {
            return ""
        }
        let stream = Array<UInt8>(length, repeat: 0)
        context.request.body.read(stream)
        return String.fromUtf8(stream)
    }
}
