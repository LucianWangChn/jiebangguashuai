// real_gateway_adapter.cj —— localhost Gateway 的真实 HTTP/SSE 适配器
//
// 传输映射由 book/contracts/AGENT_GATEWAY_MAPPING.md 固定：
//   GET  /v1/devices/{device_id}/state
//   POST /v1/commands
//   GET  /v1/devices/{device_id}/events (SSE)
//
// URL、Bearer Header、HTTP 状态、JSON 与 SSE 文本格式全部封装在本文件。
// Planner/Tool 只依赖 DeviceAdapter，不感知传输细节。

package agent.adapter

import agent.contract.*
import agent.internal.*
import std.collection.*
import std.convert.*
import std.env.*
import std.io.*
import std.net.*
import std.sync.*
import std.time.*
import stdx.net.http.*

/// HTTP 返回。Transport 只负责传输，不解释 Device Contract。
public struct GatewayHttpResponse {
    public let status: Int64
    public let body: String

    public init(status: Int64, body: String) {
        this.status = status
        this.body = body
    }
}

/// 一个已经完成的 SSE frame。
public struct GatewaySseEvent {
    public let event: String
    public let data: String

    public init(event: String, data: String) {
        this.event = event
        this.data = data
    }
}

/// 增量 SSE parser：忽略全部注释心跳，空行完成一个 frame。
public class GatewaySseParser {
    private var eventName: String = ""
    private var dataLines: ArrayList<String> = ArrayList<String>()

    public init() {}

    public func feedLine(rawLine: String): Option<GatewaySseEvent> {
        let line = rawLine.removeSuffix("\r")
        if (line.isEmpty()) {
            return finishFrame()
        }
        if (line.startsWith(":")) {
            return None
        }
        if (line.startsWith("event:")) {
            eventName = fieldValue(line.removePrefix("event:"))
            return None
        }
        if (line.startsWith("data:")) {
            dataLines.add(fieldValue(line.removePrefix("data:")))
            return None
        }
        // id/retry/未知字段均属于传输元数据；不进入 Device Contract。
        return None
    }

    private func finishFrame(): Option<GatewaySseEvent> {
        if (eventName.isEmpty() || dataLines.size == 0) {
            reset()
            return None
        }
        let data = StringBuilder()
        for (i in 0..dataLines.size) {
            if (i > 0) {
                data.append("\n")
            }
            data.append(dataLines[i])
        }
        let frame = GatewaySseEvent(eventName, data.toString())
        reset()
        return Some(frame)
    }

    private func fieldValue(value: String): String {
        if (value.startsWith(" ")) {
            return value.removePrefix(" ")
        }
        return value
    }

    private func reset(): Unit {
        eventName = ""
        dataLines = ArrayList<String>()
    }
}

/// 可主动停止的事件订阅句柄；stop 必须幂等。
public interface GatewayEventSubscription {
    func stop(): Unit
}

/// 可注入 Transport，便于在不接触实体设备的情况下验证 Adapter。
public interface GatewayTransport {
    func request(method: String, path: String, body: Option<String>, accept: String): GatewayHttpResponse

    /// onConnected 在每次 SSE HTTP 连接成功后调用；仅返回 true 时才交付事件。
    func subscribe(
        path: String,
        onEvent: (String, String) -> Unit,
        onConnected: () -> Bool
    ): GatewayEventSubscription
}

private class GatewayClientFactory {
    private static let CONNECT_TIMEOUT_MS: Int64 = 3000

    public static func build(readTimeoutMs: Int64, endpointPort: Int64): Client {
        let builder = ClientBuilder()
        builder.readTimeout(Duration.millisecond * readTimeoutMs)
        let connector = { address: SocketAddress =>
            validateEndpoint(address, endpointPort)
            let socket = TcpSocket(address)
            socket.readTimeout = Duration.millisecond * readTimeoutMs
            socket.writeTimeout = Duration.millisecond * readTimeoutMs
            socket.connect(timeout: Duration.millisecond * CONNECT_TIMEOUT_MS)
            return socket
        }
        builder.connector(connector)
        return builder.build()
    }

    /// stdx resolves proxies and redirects before invoking connector. Enforce the
    /// original localhost endpoint here so neither can move a request elsewhere.
    private static func validateEndpoint(address: SocketAddress, endpointPort: Int64): Unit {
        match (address as IPSocketAddress) {
            case Some(endpoint) =>
                if (!endpoint.address.isLoopback() || Int64(endpoint.port) != endpointPort) {
                    throw ContractError("Gateway transport refused a non-target endpoint")
                }
            case None => throw ContractError("Gateway transport requires an IP socket endpoint")
        }
    }
}

/// stdx.net.http Transport。Bearer token 只作为内存 Header 发送。
public class StdHttpGatewayTransport <: GatewayTransport {
    private static let proxyEnvMutex: Mutex = Mutex()
    private let baseUrl: String
    private let endpointPort: Int64
    private let bearerToken: String
    private let requestTimeoutMs: Int64
    private let sseReadTimeoutMs: Int64

    public init(
        baseUrl: String,
        bearerToken!: String = "",
        requestTimeoutMs!: Int64 = 35000,
        sseReadTimeoutMs!: Int64 = 45000
    ) {
        if (requestTimeoutMs < 30000) {
            throw ContractError("RealGatewayAdapter: request timeout must be at least 30000ms")
        }
        if (sseReadTimeoutMs <= 0) {
            throw ContractError("RealGatewayAdapter: SSE read timeout must be positive")
        }
        let normalized = validateBaseUrl(baseUrl)
        ensureLocalNoProxy()
        this.baseUrl = normalized
        this.endpointPort = baseUrlPort(normalized)
        this.bearerToken = bearerToken
        this.requestTimeoutMs = requestTimeoutMs
        this.sseReadTimeoutMs = sseReadTimeoutMs
    }

    public func request(method: String, path: String, body: Option<String>, accept: String): GatewayHttpResponse {
        let client = GatewayClientFactory.build(requestTimeoutMs, endpointPort)
        try {
            let builder = HttpRequestBuilder().url(baseUrl + path)
            builder.header("Accept", accept)
            if (!bearerToken.isEmpty()) {
                builder.header("Authorization", "Bearer ${bearerToken}")
            }
            match (body) {
                case Some(value) =>
                    builder.header("Content-Type", "application/json")
                    builder.body(value)
                case None => ()
            }
            if (method == "GET") {
                builder.get()
            } else if (method == "POST") {
                builder.post()
            } else {
                throw ContractError("Gateway transport: unsupported method '${method}'")
            }
            let response = client.send(builder.build())
            let content = StringReader(response.body).readToEnd()
            return GatewayHttpResponse(Int64(response.status), content)
        } catch (e: Exception) {
            throw ContractError("Gateway transport failed: ${e.message}")
        } finally {
            client.close()
        }
    }

    public func subscribe(
        path: String,
        onEvent: (String, String) -> Unit,
        onConnected: () -> Bool
    ): GatewayEventSubscription {
        let subscription = StdHttpEventSubscription(
            baseUrl,
            endpointPort,
            bearerToken,
            path,
            sseReadTimeoutMs,
            onEvent,
            onConnected
        )
        subscription.start()
        return subscription
    }

    /// 只允许 http://127.0.0.1[:port] 或 http://localhost[:port]，可带一个尾斜杠。
    private static func validateBaseUrl(value: String): String {
        let normalized = value.removeSuffix("/")
        if (normalized == "http://127.0.0.1" || normalized == "http://localhost") {
            return normalized
        }
        let ipPrefix = "http://127.0.0.1:"
        if (normalized.startsWith(ipPrefix)) {
            validatePort(normalized.removePrefix(ipPrefix))
            return normalized
        }
        let hostPrefix = "http://localhost:"
        if (normalized.startsWith(hostPrefix)) {
            validatePort(normalized.removePrefix(hostPrefix))
            return normalized
        }
        throw ContractError(
            "RealGatewayAdapter: base URL must be http://127.0.0.1[:port] or http://localhost[:port]"
        )
    }

    private static func validatePort(port: String): Unit {
        if (port.isEmpty()) {
            throw ContractError("RealGatewayAdapter: localhost port must not be empty")
        }
        for (byte in port.toArray()) {
            let value = UInt64(byte)
            if (value < 0x30 || value > 0x39) {
                throw ContractError("RealGatewayAdapter: localhost port must be numeric")
            }
        }
        let parsed = try {
            Int64.parse(port)
        } catch (_: Exception) {
            throw ContractError("RealGatewayAdapter: localhost port is invalid")
        }
        if (parsed < 1 || parsed > 65535) {
            throw ContractError("RealGatewayAdapter: localhost port is outside 1..65535")
        }
    }

    private static func baseUrlPort(value: String): Int64 {
        let ipPrefix = "http://127.0.0.1:"
        if (value.startsWith(ipPrefix)) {
            return Int64.parse(value.removePrefix(ipPrefix))
        }
        let hostPrefix = "http://localhost:"
        if (value.startsWith(hostPrefix)) {
            return Int64.parse(value.removePrefix(hostPrefix))
        }
        return 80
    }

    /// stdx honors process proxy variables. Merge both spellings before any
    /// Client is built; the connector guard remains the final safety boundary.
    private static func ensureLocalNoProxy(): Unit {
        proxyEnvMutex.lock()
        try {
            mergeNoProxy("NO_PROXY")
            mergeNoProxy("no_proxy")
        } finally {
            proxyEnvMutex.unlock()
        }
    }

    private static func mergeNoProxy(name: String): Unit {
        let required = "127.0.0.1,localhost"
        match (getVariable(name)) {
            case Some(value) =>
                if (value.trimAscii().isEmpty()) {
                    setVariable(name, required)
                } else if (!value.contains("127.0.0.1") || !value.contains("localhost")) {
                    setVariable(name, value + "," + required)
                }
            case None => setVariable(name, required)
        }
    }
}

/// 一个 stdx SSE 订阅。EOF/异常后有界指数退避；stop 关闭当前 Client 解除阻塞。
private class StdHttpEventSubscription <: GatewayEventSubscription {
    private let baseUrl: String
    private let endpointPort: Int64
    private let bearerToken: String
    private let path: String
    private let readTimeoutMs: Int64
    private let onEvent: (String, String) -> Unit
    private let onConnected: () -> Bool
    private let mutex: Mutex = Mutex()
    private var active: Bool = true
    private var client: Option<Client> = None

    public init(
        baseUrl: String,
        endpointPort: Int64,
        bearerToken: String,
        path: String,
        readTimeoutMs: Int64,
        onEvent: (String, String) -> Unit,
        onConnected: () -> Bool
    ) {
        this.baseUrl = baseUrl
        this.endpointPort = endpointPort
        this.bearerToken = bearerToken
        this.path = path
        this.readTimeoutMs = readTimeoutMs
        this.onEvent = onEvent
        this.onConnected = onConnected
    }

    public func start(): Unit {
        spawn { reconnectLoop() }
        ()
    }

    public func stop(): Unit {
        var current: Option<Client> = None
        mutex.lock()
        try {
            if (!active) {
                return
            }
            active = false
            current = client
            client = None
        } finally {
            mutex.unlock()
        }
        match (current) {
            case Some(value) => try { value.close() } catch (_: Exception) {}
            case None => ()
        }
    }

    private func isActive(): Bool {
        mutex.lock()
        try {
            return active
        } finally {
            mutex.unlock()
        }
    }

    private func installClient(value: Client): Bool {
        mutex.lock()
        try {
            if (!active) {
                return false
            }
            client = Some(value)
            return true
        } finally {
            mutex.unlock()
        }
    }

    private func clearClient(): Unit {
        mutex.lock()
        try {
            client = None
        } finally {
            mutex.unlock()
        }
    }

    private func reconnectLoop(): Unit {
        var backoffMs: Int64 = 250
        while (isActive()) {
            let connected = try {
                runOnce()
            } catch (_: Exception) {
                false
            }
            if (!isActive()) {
                return
            }
            if (connected) {
                backoffMs = 250
            } else if (backoffMs < 4000) {
                backoffMs *= 2
                if (backoffMs > 4000) {
                    backoffMs = 4000
                }
            }
            waitBackoff(backoffMs)
        }
    }

    private func runOnce(): Bool {
        if (!isActive()) {
            return false
        }
        let current = GatewayClientFactory.build(readTimeoutMs, endpointPort)
        if (!installClient(current)) {
            current.close()
            return false
        }
        var connected = false
        try {
            let builder = HttpRequestBuilder().url(baseUrl + path)
            builder.header("Accept", "text/event-stream")
            builder.header("Cache-Control", "no-cache")
            if (!bearerToken.isEmpty()) {
                builder.header("Authorization", "Bearer ${bearerToken}")
            }
            builder.get()
            let response = current.send(builder.build())
            if (Int64(response.status) != 200) {
                let _ = try { StringReader(response.body).readToEnd() } catch (_: Exception) { "" }
                return false
            }
            let calibrated = try { onConnected() } catch (_: Exception) { false }
            if (!calibrated) {
                return false
            }
            connected = true

            let parser = GatewaySseParser()
            let reader = StringReader(response.body)
            while (isActive()) {
                match (reader.readln()) {
                    case Some(line) =>
                        match (parser.feedLine(line)) {
                            case Some(frame) =>
                                if (isActive()) {
                                    try { onEvent(frame.event, frame.data) } catch (_: Exception) {}
                                }
                            case None => ()
                        }
                    case None => break
                }
            }
            return connected
        } finally {
            clearClient()
            try { current.close() } catch (_: Exception) {}
        }
    }

    private func waitBackoff(totalMs: Int64): Unit {
        var waited: Int64 = 0
        while (waited < totalMs && isActive()) {
            let step = if (totalMs - waited > 100) { 100 } else { totalMs - waited }
            sleep(Duration.millisecond * step)
            waited += step
        }
    }
}

/// Adapter-level subscription token. It is published before transport startup,
/// so an unsubscribe racing with subscribe can deactivate it immediately. Event
/// delivery and stop share a reentrant lock: after stop returns, no new callback
/// can begin, while a callback may still unsubscribe itself safely.
private class AdapterSubscriptionToken {
    public let generation: Int64
    private let deliveryOwner: ReadWriteLock = ReadWriteLock()
    private let deliveryMutex: UniqueLock
    private var active: Bool = true
    private var handle: Option<GatewayEventSubscription> = None

    public init(generation: Int64) {
        this.generation = generation
        deliveryMutex = deliveryOwner.writeLock
    }

    public func isActive(): Bool {
        deliveryMutex.lock()
        try {
            return active
        } finally {
            deliveryMutex.unlock()
        }
    }

    public func install(value: GatewayEventSubscription): Unit {
        var stopLateHandle = false
        deliveryMutex.lock()
        try {
            if (active) {
                handle = Some(value)
            } else {
                stopLateHandle = true
            }
        } finally {
            deliveryMutex.unlock()
        }
        if (stopLateHandle) {
            value.stop()
        }
    }

    public func deliver(callback: () -> Unit): Unit {
        deliveryMutex.lock()
        try {
            if (active) {
                callback()
            }
        } finally {
            deliveryMutex.unlock()
        }
    }

    public func stop(): Unit {
        var current: Option<GatewayEventSubscription> = None
        deliveryMutex.lock()
        try {
            if (!active) {
                return
            }
            active = false
            current = handle
            handle = None
        } finally {
            deliveryMutex.unlock()
        }
        match (current) {
            case Some(value) => value.stop()
            case None => ()
        }
    }
}

/// DeviceAdapter 的正式 Gateway 实现。
public class RealGatewayAdapter <: DeviceAdapter {
    private let transport: GatewayTransport
    private let subscriptions: HashMap<String, AdapterSubscriptionToken> =
        HashMap<String, AdapterSubscriptionToken>()
    private let mutex: Mutex = Mutex()
    private var nextSubscriptionGeneration: Int64 = 0

    public init(baseUrl!: String = "http://127.0.0.1:8787", bearerToken!: String = "") {
        transport = StdHttpGatewayTransport(baseUrl, bearerToken: bearerToken)
    }

    public init(transport: GatewayTransport) {
        this.transport = transport
    }

    public func getProfileState(deviceId: String): ProfileDeviceSnapshot {
        let response = transport.request("GET", devicePath(deviceId, "/state"), None, "application/json")
        if (response.status != 200) {
            throw ContractError("Gateway get_state failed with HTTP ${response.status}")
        }
        let snapshot = ProfileDeviceSnapshot.fromJson(response.body)
        if (snapshot.deviceId() != deviceId) {
            throw ContractError("Gateway get_state returned a different device_id")
        }
        return snapshot
    }

    public func getState(deviceId: String): DeviceSnapshot {
        match (getProfileState(deviceId)) {
            case ProfileDeviceSnapshot.Lighting(snapshot) => return snapshot
            case ProfileDeviceSnapshot.Environment(_) =>
                throw ContractError("Gateway device '${deviceId}' is not a lighting profile")
        }
    }

    public func getEnvState(deviceId: String): EnvDeviceSnapshot {
        match (getProfileState(deviceId)) {
            case ProfileDeviceSnapshot.Environment(snapshot) => return snapshot
            case ProfileDeviceSnapshot.Lighting(_) =>
                throw ContractError("Gateway device '${deviceId}' is not an environment profile")
        }
    }

    /// Mutating Agent flows require exclusive command ownership. The Gateway
    /// publishes that runtime fact through /health; absence or ambiguity must
    /// fail closed before Planner/Tool can issue the first POST.
    public func requireAgentControlOwner(): Unit {
        let response = transport.request("GET", "/health", None, "application/json")
        if (response.status != 200) {
            throw ContractError("Gateway command admission failed with HTTP ${response.status}")
        }
        let root = JsonUtil.expectObject(JsonUtil.parse(response.body), "GatewayHealth")
        let ok = JsonUtil.expectBool(JsonUtil.require(root, "ok", "GatewayHealth"), "ok")
        if (!ok) {
            throw ContractError("Gateway command admission requires health ok=true")
        }
        let gateway = JsonUtil.expectObject(
            JsonUtil.require(root, "gateway", "GatewayHealth"),
            "GatewayHealth.gateway"
        )
        let owner = JsonUtil.expectString(
            JsonUtil.require(gateway, "control_owner", "GatewayHealth.gateway"),
            "control_owner"
        )
        if (owner != "agent") {
            throw ContractError(
                "Gateway command admission requires control_owner=agent, got '${owner}'"
            )
        }
    }

    public func requireCommandAdmission(): Unit {
        requireAgentControlOwner()
    }

    public func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult {
        return sendCommand(SetLightCommand(requestId, deviceId, power).toJson(), requestId)
    }

    public func setControlMode(deviceId: String, mode: ControlMode, requestId: String): ToolExecutionResult {
        return sendCommand(SetControlModeCommand(requestId, deviceId, mode).toJson(), requestId)
    }

    public func subscribeEvents(deviceId: String, callback: (DeviceEvent) -> Unit): Unit {
        let token = publishSubscription(deviceId)
        try {
            // 发布 token 后再验证设备；并发 unsubscribe 可立即取消尚未创建的连接。
            let _ = getState(deviceId)
            if (!token.isActive()) {
                return
            }
            let handle = transport.subscribe(
                devicePath(deviceId, "/events"),
                { eventName: String, data: String =>
                    if (token.isActive()) {
                        try {
                            let event = DeviceEvent.fromJson(data)
                            if (event.name() == eventName && eventDeviceId(event) == deviceId) {
                                token.deliver({ => callback(event) })
                            }
                        } catch (_: Exception) {
                            // 非法、事件名错配或异设备数据不能进入 Planner。
                        }
                    }
                },
                { =>
                    if (!token.isActive()) {
                        return false
                    }
                    try {
                        let _ = getState(deviceId)
                        token.isActive()
                    } catch (_: Exception) {
                        false
                    }
                }
            )
            token.install(handle)
        } catch (e: Exception) {
            removeSubscription(deviceId, token)
            throw e
        }
    }

    public func unsubscribeEvents(deviceId: String): Unit {
        var token: Option<AdapterSubscriptionToken> = None
        mutex.lock()
        try {
            token = subscriptions.get(deviceId)
            subscriptions.remove(deviceId)
        } finally {
            mutex.unlock()
        }
        match (token) {
            case Some(value) => value.stop()
            case None => ()
        }
    }

    private func publishSubscription(deviceId: String): AdapterSubscriptionToken {
        var old: Option<AdapterSubscriptionToken> = None
        var token: AdapterSubscriptionToken = AdapterSubscriptionToken(0)
        mutex.lock()
        try {
            nextSubscriptionGeneration += 1
            token = AdapterSubscriptionToken(nextSubscriptionGeneration)
            old = subscriptions.get(deviceId)
            subscriptions.remove(deviceId)
            subscriptions.add(deviceId, token)
        } finally {
            mutex.unlock()
        }
        match (old) {
            case Some(value) => value.stop()
            case None => ()
        }
        return token
    }

    private func removeSubscription(deviceId: String, token: AdapterSubscriptionToken): Unit {
        mutex.lock()
        try {
            match (subscriptions.get(deviceId)) {
                case Some(current) =>
                    if (current.generation == token.generation) {
                        subscriptions.remove(deviceId)
                    }
                case None => ()
            }
        } finally {
            mutex.unlock()
        }
        token.stop()
    }

    private func sendCommand(commandJson: String, requestId: String): ToolExecutionResult {
        if (requestId.isEmpty()) {
            return routingFailure(requestId, "request_id must not be empty")
        }
        try {
            let response = transport.request("POST", "/v1/commands", Some(commandJson), "application/json")
            if (response.status >= 500) {
                return unknownResult(requestId, "Gateway command result is uncertain after HTTP ${response.status}")
            }
            if (response.status >= 200 && response.status < 300 && response.status != 200) {
                return unknownResult(requestId, "Gateway returned a non-contract success status HTTP ${response.status}")
            }
            if (response.status != 200) {
                return routingFailure(requestId, "Gateway command rejected with HTTP ${response.status}")
            }
            let result = try {
                ToolExecutionResult.fromJson(response.body)
            } catch (_: Exception) {
                return unknownResult(requestId, "Gateway returned an invalid command response")
            }
            if (resultRequestId(result) != requestId) {
                return unknownResult(requestId, "Gateway returned a different request_id")
            }
            return result
        } catch (e: Exception) {
            // 发送是否已到达 Gateway 无法确认，必须保守返回 UNKNOWN。
            return unknownResult(requestId, "Gateway command transport failed: ${e.message}")
        }
    }

    private func resultRequestId(result: ToolExecutionResult): String {
        match (result) {
            case ToolExecutionResult.Success(value) => value.request_id
            case ToolExecutionResult.Failed(value) => value.request_id
            case ToolExecutionResult.Unknown(value) => value.request_id
        }
    }

    private func eventDeviceId(event: DeviceEvent): String {
        match (event) {
            case DeviceEvent.MotionChanged(value) => value.device_id
            case DeviceEvent.BrightnessChanged(value) => value.device_id
            case DeviceEvent.LightReportedChanged(value) => value.device_id
            case DeviceEvent.ControlModeChanged(value) => value.device_id
        }
    }

    private func unknownResult(requestId: String, message: String): ToolExecutionResult {
        let safeId = if (requestId.isEmpty()) { "UNKNOWN_REQUEST" } else { requestId }
        return ToolExecutionResult.Unknown(ToolExecutionUnknown(safeId, ToolTimeoutError(message)))
    }

    private func routingFailure(requestId: String, message: String): ToolExecutionResult {
        let safeId = if (requestId.isEmpty()) { "UNKNOWN_REQUEST" } else { requestId }
        return ToolExecutionResult.Failed(ToolExecutionFailed(
            safeId,
            ToolFailedError.Tool(ToolError(ToolErrorCode.ROUTING_ERROR, message))
        ))
    }

    private func devicePath(deviceId: String, suffix: String): String {
        if (deviceId.isEmpty()) {
            throw ContractError("device_id must not be empty")
        }
        return "/v1/devices/${percentEncode(deviceId)}${suffix}"
    }

    private func percentEncode(value: String): String {
        let hex = "0123456789ABCDEF".toRuneArray()
        let out = StringBuilder()
        for (byte in value.toArray()) {
            let number = UInt64(byte)
            if ((number >= 0x41 && number <= 0x5A) || (number >= 0x61 && number <= 0x7A) ||
                (number >= 0x30 && number <= 0x39) || number == 0x2D || number == 0x2E ||
                number == 0x5F || number == 0x7E) {
                out.append(Rune(UInt32(number)))
            } else {
                out.append(Rune(0x25))
                out.append(hex[Int64((number >> 4) & 0x0F)])
                out.append(hex[Int64(number & 0x0F)])
            }
        }
        return out.toString()
    }
}
