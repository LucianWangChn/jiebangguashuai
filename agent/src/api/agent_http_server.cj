// agent_http_server.cj —— Agent HTTP API（agent.api 包）
//
// 目标：让 Harmony 页面通过 Agent 提供的本机 HTTP API 访问正式 Gateway，
// 而不是让页面直接依赖 Gateway 的 /v1 传输细节。Agent API 是 Harmony 与
// 正式 Gateway 之间的中转层：
//
//   Harmony (ArkTS)  --HTTP/SSE-->  Agent HTTP API  --stdx-->  正式 Gateway
//
// 端点（与 Harmony 页面 AgentClient 的调用一致）：
//   GET  /health                                        → 运行状态 + 上游可达性
//   GET  /api/v1/devices/{device_id}/snapshot           → DeviceSnapshot JSON
//   POST /api/v1/devices/{device_id}/commands           → Command JSON → ToolExecutionResult JSON
//   GET  /api/v1/devices/{device_id}/events             → SSE：转发 Gateway DeviceEvent
//   POST /api/v1/autonomy/confirm                       → 501（正式自治链未建立，诚实返回）
//
// 安全边界：
//   - 默认只绑定 127.0.0.1；需要真机访问时用 JBG_AGENT_API_ADDR 显式改为局域网地址。
//   - 命令端点只转发到当前 RealGatewayAdapter 已封装的 Tool 语义
//     （request_id 幂等、ACK + 影子回读、UNKNOWN 保守映射），不额外拼接 Gateway 细节。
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

/// SSE 客户端状态：闭包不能捕获可变局部变量，用包装对象承载。
private class SseClientState {
    public var keepGoing: Bool = true
    public let writeMutex: Mutex = Mutex()
}

/// Agent HTTP API 服务。持有 DeviceAdapter（正式 Gateway 适配器）与目标设备。
public class AgentHttpApiServer {
    private let adapter: DeviceAdapter
    private let deviceId: String
    private let server: Server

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
            let result = match (command) {
                case Command.SetLight(c) => adapter.setLight(c.device_id, c.power, c.request_id)
                case Command.SetControlMode(c) => adapter.setControlMode(c.device_id, c.mode, c.request_id)
            }
            jsonResponse(context, 200, result.toJson())
        } catch (e: Exception) {
            jsonResponse(context, 400, "{\"error\":\"${e.message}\"}")
        }
    }

    /// GET /api/v1/devices/{device_id}/events —— SSE：订阅 Gateway 事件并转发 DeviceEvent。
    private func handleEvents(context: HttpContext): Unit {
        if (context.request.method != "GET") {
            jsonResponse(context, 405, "{\"error\":\"method not allowed\"}")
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
        let state = SseClientState()
        // 订阅回调在 stdx SSE 读取线程执行；writer 写入需互斥。
        adapter.subscribeEvents(deviceId, { event: DeviceEvent =>
            if (state.keepGoing) {
                state.writeMutex.lock()
                try {
                    writer.write(sseFrame(event).toArray())
                } catch (_: Exception) {
                    state.keepGoing = false
                } finally {
                    state.writeMutex.unlock()
                }
            }
        })
        // 阻塞保持连接：心跳 + 客户端断开检测。
        while (state.keepGoing) {
            sleep(Duration.second * 15)
            if (state.keepGoing) {
                state.writeMutex.lock()
                try {
                    writer.write(": heartbeat\n\n".toArray())
                } catch (_: Exception) {
                    state.keepGoing = false
                } finally {
                    state.writeMutex.unlock()
                }
            }
        }
        try {
            adapter.unsubscribeEvents(deviceId)
        } catch (_: Exception) {
            ()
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
