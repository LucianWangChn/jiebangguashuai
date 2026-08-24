// test_real_adapter.cj —— RealGatewayAdapter 的离线传输映射测试
//
// 使用可注入 FakeGatewayTransport，不访问真实 Gateway、不控制实体设备。

package agent.test

import agent.adapter.*
import agent.contract.*
import agent.internal.*
import agent.planner.*
import std.env.*
import std.sync.*
import std.time.*

private let SNAPSHOT: String =
    "{\"device\":{\"schema_version\":\"0.1-rc1\",\"type\":\"state\"," +
    "\"device_id\":\"room_node_01\",\"boot_id\":\"boot-real-test\",\"seq\":9,\"uptime_ms\":1234," +
    "\"sensors\":{\"motion_detected\":false,\"is_bright\":true}," +
    "\"actuators\":{\"light\":{\"reported\":{\"power\":\"OFF\"}}},\"control_mode\":\"AUTO\"}," +
    "\"gateway\":{\"availability\":\"ONLINE\",\"last_state_age_ms\":25}}"

private let OTHER_DEVICE_SNAPSHOT: String =
    "{\"device\":{\"schema_version\":\"0.1-rc1\",\"type\":\"state\"," +
    "\"device_id\":\"room_node_99\",\"boot_id\":\"boot-real-test\",\"seq\":9,\"uptime_ms\":1234," +
    "\"sensors\":{\"motion_detected\":false,\"is_bright\":true}," +
    "\"actuators\":{\"light\":{\"reported\":{\"power\":\"OFF\"}}},\"control_mode\":\"AUTO\"}," +
    "\"gateway\":{\"availability\":\"ONLINE\",\"last_state_age_ms\":25}}"

private let ENV_SNAPSHOT: String =
    "{\"device\":{\"schema_version\":\"0.2-env-draft1\",\"type\":\"state\"," +
    "\"device_id\":\"env_node_01\",\"boot_id\":\"boot-env-test\",\"seq\":4,\"uptime_ms\":800," +
    "\"sensors\":{\"temperature\":24.5,\"humidity\":55.25}}," +
    "\"gateway\":{\"availability\":\"ONLINE\",\"last_state_age_ms\":25}}"

private let LIGHT_SUCCESS: String =
    "{\"request_id\":\"real-light-1\",\"status\":\"SUCCESS\"," +
    "\"result\":{\"reported\":{\"light\":{\"power\":\"ON\"}}}}"

private let MODE_SUCCESS: String =
    "{\"request_id\":\"real-mode-1\",\"status\":\"SUCCESS\"," +
    "\"result\":{\"reported\":{\"control_mode\":\"REMOTE\"}}}"

private let HEALTH_AGENT: String =
    "{\"ok\":true,\"gateway\":{\"control_owner\":\"agent\"}}"

private let MOTION_EVENT: String =
    "{\"schema_version\":\"0.1-rc1\",\"type\":\"event\",\"device_id\":\"room_node_01\"," +
    "\"boot_id\":\"boot-real-test\",\"seq\":10,\"uptime_ms\":1300," +
    "\"name\":\"motion_changed\",\"data\":{\"from\":false,\"to\":true}}"

private class FakeGatewaySubscription <: GatewayEventSubscription {
    public var stopped: Bool = false

    public init() {}

    public func stop(): Unit {
        stopped = true
    }
}

private class FakeGatewayTransport <: GatewayTransport {
    public var stateStatus: Int64 = 200
    public var stateBody: String = SNAPSHOT
    public var commandStatus: Int64 = 200
    public var commandBody: String = LIGHT_SUCCESS
    public var lastMethod: String = ""
    public var lastPath: String = ""
    public var lastBody: String = ""
    public var lastAccept: String = ""
    public var lastSubscription: Option<FakeGatewaySubscription> = None
    public var lastSubscribePath: String = ""
    public var throwOnRequest: Bool = false
    public var stateRequests: Int64 = 0
    public var connectCallbacks: Int64 = 0
    public var eventName: String = "motion_changed"
    public var eventData: String = MOTION_EVENT
    public var failStateRequest: Int64 = -1
    public var healthStatus: Int64 = 200
    public var healthBody: String = HEALTH_AGENT
    public var healthRequests: Int64 = 0
    public var postRequests: Int64 = 0

    public init() {}

    public func request(method: String, path: String, body: Option<String>, accept: String): GatewayHttpResponse {
        if (throwOnRequest) {
            throw ContractError("simulated transport failure")
        }
        lastMethod = method
        lastPath = path
        lastAccept = accept
        match (body) {
            case Some(value) => lastBody = value
            case None => lastBody = ""
        }
        if (method == "GET" && path == "/health") {
            healthRequests += 1
            return GatewayHttpResponse(healthStatus, healthBody)
        }
        if (method == "GET") {
            stateRequests += 1
            if (stateRequests == failStateRequest) {
                return GatewayHttpResponse(503, "calibration unavailable")
            }
            return GatewayHttpResponse(stateStatus, stateBody)
        }
        postRequests += 1
        return GatewayHttpResponse(commandStatus, commandBody)
    }

    public func subscribe(
        path: String,
        onEvent: (String, String) -> Unit,
        onConnected: () -> Bool
    ): GatewayEventSubscription {
        lastSubscribePath = path
        let handle = FakeGatewaySubscription()
        lastSubscription = Some(handle)
        connectCallbacks += 1
        if (onConnected()) {
            onEvent(eventName, eventData)
        }
        return handle
    }
}

private class BlockingGatewaySubscription <: GatewayEventSubscription {
    private let mutex: Mutex = Mutex()
    private var stopped: Bool = false

    public init() {}

    public func stop(): Unit {
        mutex.lock()
        try {
            stopped = true
        } finally {
            mutex.unlock()
        }
    }

    public func isStopped(): Bool {
        mutex.lock()
        try {
            return stopped
        } finally {
            mutex.unlock()
        }
    }
}

/// Deterministically pauses subscribe before it returns its handle. This
/// reproduces the old publish-after-start race without relying on timing luck.
private class BlockingGatewayTransport <: GatewayTransport {
    private let mutex: Mutex = Mutex()
    private var entered: Bool = false
    private var released: Bool = false
    public let subscription: BlockingGatewaySubscription = BlockingGatewaySubscription()

    public init() {}

    public func request(
        method: String,
        path: String,
        body: Option<String>,
        accept: String
    ): GatewayHttpResponse {
        let _ = method
        let _ = path
        let _ = body
        let _ = accept
        return GatewayHttpResponse(200, SNAPSHOT)
    }

    public func subscribe(
        path: String,
        onEvent: (String, String) -> Unit,
        onConnected: () -> Bool
    ): GatewayEventSubscription {
        let _ = path
        mutex.lock()
        try {
            entered = true
        } finally {
            mutex.unlock()
        }
        var waited: Int64 = 0
        while (!isReleased() && waited < 3000) {
            sleep(Duration.millisecond)
            waited += 1
        }
        let _ = onConnected()
        // Deliberately emulate a final frame racing with unsubscribe, even when
        // the transport's calibration callback has already returned false.
        onEvent("motion_changed", MOTION_EVENT)
        return subscription
    }

    public func hasEntered(): Bool {
        mutex.lock()
        try {
            return entered
        } finally {
            mutex.unlock()
        }
    }

    public func release(): Unit {
        mutex.lock()
        try {
            released = true
        } finally {
            mutex.unlock()
        }
    }

    private func isReleased(): Bool {
        mutex.lock()
        try {
            return released
        } finally {
            mutex.unlock()
        }
    }
}

private class ThreadFlag {
    private let mutex: Mutex = Mutex()
    private var value: Bool = false

    public init() {}

    public func set(): Unit {
        mutex.lock()
        try {
            value = true
        } finally {
            mutex.unlock()
        }
    }

    public func get(): Bool {
        mutex.lock()
        try {
            return value
        } finally {
            mutex.unlock()
        }
    }
}

private class AdapterEventCounter {
    private let mutex: Mutex = Mutex()
    private var eventCount: Int64 = 0
    private var eventName: String = ""

    public init() {}

    public func record(event: DeviceEvent): Unit {
        mutex.lock()
        try {
            eventCount += 1
            eventName = event.name()
        } finally {
            mutex.unlock()
        }
    }

    public func count(): Int64 {
        mutex.lock()
        try {
            return eventCount
        } finally {
            mutex.unlock()
        }
    }

    public func lastName(): String {
        mutex.lock()
        try {
            return eventName
        } finally {
            mutex.unlock()
        }
    }
}

public class RealAdapterTests {
    public static func run(): Int64 {
        println("========== RealGatewayAdapter 离线映射 ==========")
        let h = TestHarness()
        let transport = FakeGatewayTransport()
        let adapter = RealGatewayAdapter(transport)

        let snapshot = adapter.getState("room_node_01")
        h.check(snapshot.device.device_id == "room_node_01", "real adapter: state device_id")
        h.check(snapshot.gateway.availability == Availability.ONLINE, "real adapter: state availability")
        h.check(transport.lastMethod == "GET", "real adapter: get_state uses GET")
        h.check(transport.lastPath == "/v1/devices/room_node_01/state", "real adapter: state path")

        transport.stateBody = ENV_SNAPSHOT
        let envSnapshot = adapter.getEnvState("env_node_01")
        h.check(envSnapshot.device.sensors.temperature == 24.5 &&
            envSnapshot.device.sensors.humidity == 55.25,
            "real adapter: environment schema routed to EnvDeviceSnapshot")
        var envAsLightingRejected = false
        try {
            let _ = adapter.getState("env_node_01")
        } catch (_: Exception) {
            envAsLightingRejected = true
        }
        h.check(envAsLightingRejected, "real adapter: environment profile cannot masquerade as lighting")
        transport.stateBody = SNAPSHOT

        adapter.requireAgentControlOwner()
        h.check(transport.lastMethod == "GET" && transport.lastPath == "/health" &&
            transport.healthRequests == 1,
            "real adapter: command admission reads Gateway health")

        let admissionTransport = FakeGatewayTransport()
        let admissionAdapter = RealGatewayAdapter(admissionTransport)
        admissionTransport.healthBody =
            "{\"ok\":true,\"gateway\":{\"control_owner\":\"presence_policy\"}}"
        var presenceOwnerRejected = false
        try {
            admissionAdapter.requireAgentControlOwner()
        } catch (_: Exception) {
            presenceOwnerRejected = true
        }
        admissionTransport.healthBody = "{\"ok\":true,\"gateway\":{}}"
        var missingOwnerRejected = false
        try {
            admissionAdapter.requireAgentControlOwner()
        } catch (_: Exception) {
            missingOwnerRejected = true
        }
        admissionTransport.healthBody =
            "{\"ok\":true,\"gateway\":{\"control_owner\":17}}"
        var invalidOwnerRejected = false
        try {
            admissionAdapter.requireAgentControlOwner()
        } catch (_: Exception) {
            invalidOwnerRejected = true
        }
        admissionTransport.healthStatus = 503
        admissionTransport.healthBody = "{}"
        var healthHttpRejected = false
        try {
            admissionAdapter.requireAgentControlOwner()
        } catch (_: Exception) {
            healthHttpRejected = true
        }
        admissionTransport.healthStatus = 200
        admissionTransport.throwOnRequest = true
        var healthTransportRejected = false
        try {
            admissionAdapter.requireAgentControlOwner()
        } catch (_: Exception) {
            healthTransportRejected = true
        }
        h.check(presenceOwnerRejected && missingOwnerRejected && invalidOwnerRejected &&
            healthHttpRejected && healthTransportRejected,
            "real adapter: ambiguous command ownership fails closed")
        h.check(admissionTransport.postRequests == 0,
            "real adapter: failed command admission performs no POST")

        transport.stateStatus = 404
        var stateHttpRejected = false
        try {
            let _ = adapter.getState("room_node_01")
        } catch (_: Exception) {
            stateHttpRejected = true
        }
        h.check(stateHttpRejected, "real adapter: get_state non-200 rejected")
        transport.stateStatus = 200

        transport.stateBody = "not-json"
        var stateJsonRejected = false
        try {
            let _ = adapter.getState("room_node_01")
        } catch (_: Exception) {
            stateJsonRejected = true
        }
        h.check(stateJsonRejected, "real adapter: get_state invalid JSON rejected")

        transport.stateBody = OTHER_DEVICE_SNAPSHOT
        var otherDeviceRejected = false
        try {
            let _ = adapter.getState("room_node_01")
        } catch (_: Exception) {
            otherDeviceRejected = true
        }
        h.check(otherDeviceRejected, "real adapter: get_state different device_id rejected")
        transport.stateBody = SNAPSHOT

        let light = adapter.setLight("room_node_01", Power.ON, "real-light-1")
        h.check(light.toJson() == LIGHT_SUCCESS, "real adapter: set_light parses result")
        h.check(transport.lastMethod == "POST" && transport.lastPath == "/v1/commands",
            "real adapter: command endpoint")
        h.check(transport.lastBody.contains("\"command\":\"set_light\"") &&
            transport.lastBody.contains("\"request_id\":\"real-light-1\""),
            "real adapter: set_light request body")

        transport.commandBody = MODE_SUCCESS
        let mode = adapter.setControlMode("room_node_01", ControlMode.REMOTE, "real-mode-1")
        h.check(mode.toJson() == MODE_SUCCESS, "real adapter: set_control_mode parses result")
        h.check(transport.lastBody.contains("\"command\":\"set_control_mode\"") &&
            transport.lastBody.contains("\"mode\":\"REMOTE\""),
            "real adapter: set_control_mode request body")

        transport.commandBody = LIGHT_SUCCESS
        let mismatch = adapter.setLight("room_node_01", Power.ON, "different-request")
        h.check(mismatch.toJson().contains("\"status\":\"UNKNOWN\"") &&
            mismatch.toJson().contains("\"code\":\"RESULT_TIMEOUT\""),
            "real adapter: mismatched request_id is uncertain")

        transport.commandStatus = 503
        let unavailable = adapter.setLight("room_node_01", Power.ON, "real-http-503")
        h.check(unavailable.toJson().contains("\"status\":\"UNKNOWN\""),
            "real adapter: HTTP 5xx becomes UNKNOWN")
        transport.commandStatus = 200

        transport.commandStatus = 202
        let nonContractSuccess = adapter.setLight("room_node_01", Power.ON, "real-http-202")
        h.check(nonContractSuccess.toJson().contains("\"status\":\"UNKNOWN\""),
            "real adapter: non-contract HTTP 2xx becomes UNKNOWN")
        transport.commandStatus = 200

        transport.commandBody = "not-json"
        let malformed = adapter.setLight("room_node_01", Power.ON, "real-malformed")
        h.check(malformed.toJson().contains("\"status\":\"UNKNOWN\""),
            "real adapter: malformed command response becomes UNKNOWN")

        transport.throwOnRequest = true
        let transportFailure = adapter.setLight("room_node_01", Power.ON, "real-transport")
        h.check(transportFailure.toJson().contains("\"status\":\"UNKNOWN\""),
            "real adapter: command transport exception becomes UNKNOWN")
        transport.throwOnRequest = false

        transport.commandStatus = 400
        let rejected = adapter.setLight("room_node_01", Power.ON, "real-http-400")
        h.check(rejected.toJson().contains("\"code\":\"ROUTING_ERROR\""),
            "real adapter: explicit HTTP 4xx remains routing failure")
        transport.commandStatus = 200
        transport.commandBody = LIGHT_SUCCESS

        let counter = AdapterEventCounter()
        let statesBeforeSubscribe = transport.stateRequests
        adapter.subscribeEvents("room_node_01", { event: DeviceEvent => counter.record(event) })
        h.check(counter.count() == 1 && counter.lastName() == "motion_changed",
            "real adapter: SSE data becomes DeviceEvent")
        h.check(transport.connectCallbacks == 1 && transport.stateRequests >= statesBeforeSubscribe + 2,
            "real adapter: initial subscribe and successful connection both recalibrate state")
        h.check(transport.lastSubscribePath == "/v1/devices/room_node_01/events", "real adapter: SSE path")
        let firstSubscription = transport.lastSubscription

        transport.eventName = "brightness_changed"
        adapter.subscribeEvents("room_node_01", { event: DeviceEvent => counter.record(event) })
        h.check(counter.count() == 1, "real adapter: mismatched SSE event name is ignored")
        let oldStopped = match (firstSubscription) {
            case Some(handle) => handle.stopped
            case None => false
        }
        h.check(oldStopped, "real adapter: repeated subscribe stops old handle")

        transport.eventName = "motion_changed"
        transport.failStateRequest = transport.stateRequests + 2
        adapter.subscribeEvents("room_node_01", { event: DeviceEvent => counter.record(event) })
        h.check(counter.count() == 1,
            "real adapter: failed reconnect calibration suppresses event delivery")
        transport.failStateRequest = -1
        adapter.unsubscribeEvents("room_node_01")
        let stopped = match (transport.lastSubscription) {
            case Some(handle) => handle.stopped
            case None => false
        }
        h.check(stopped, "real adapter: unsubscribe stops transport")
        adapter.unsubscribeEvents("room_node_01")
        h.check(true, "real adapter: repeated unsubscribe is safe")

        let raceTransport = BlockingGatewayTransport()
        let raceAdapter = RealGatewayAdapter(raceTransport)
        let raceCounter = AdapterEventCounter()
        let raceFinished = ThreadFlag()
        spawn {
            try {
                raceAdapter.subscribeEvents(
                    "room_node_01", { event: DeviceEvent => raceCounter.record(event) })
            } finally {
                raceFinished.set()
            }
        }
        var raceWaited: Int64 = 0
        while (!raceTransport.hasEntered() && raceWaited < 2000) {
            sleep(Duration.millisecond)
            raceWaited += 1
        }
        h.check(raceTransport.hasEntered(),
            "real adapter: deterministic subscribe race reached pre-handle window")
        raceAdapter.unsubscribeEvents("room_node_01")
        raceTransport.release()
        raceWaited = 0
        while (!raceFinished.get() && raceWaited < 2000) {
            sleep(Duration.millisecond)
            raceWaited += 1
        }
        h.check(raceFinished.get() && raceTransport.subscription.isStopped(),
            "real adapter: late subscription handle is stopped after concurrent unsubscribe")
        h.check(raceCounter.count() == 0,
            "real adapter: final racing frame is suppressed after unsubscribe")

        let selfStopTransport = FakeGatewayTransport()
        let selfStopAdapter = RealGatewayAdapter(selfStopTransport)
        let selfStopCounter = AdapterEventCounter()
        let selfStopFinished = ThreadFlag()
        spawn {
            try {
                selfStopAdapter.subscribeEvents(
                    "room_node_01",
                    { event: DeviceEvent =>
                        selfStopCounter.record(event)
                        selfStopAdapter.unsubscribeEvents("room_node_01")
                    }
                )
            } finally {
                selfStopFinished.set()
            }
        }
        var selfStopWaited: Int64 = 0
        while (!selfStopFinished.get() && selfStopWaited < 2000) {
            sleep(Duration.millisecond)
            selfStopWaited += 1
        }
        let selfStopHandleStopped = match (selfStopTransport.lastSubscription) {
            case Some(handle) => handle.stopped
            case None => false
        }
        h.check(selfStopFinished.get() && selfStopCounter.count() == 1,
            "real adapter: callback can unsubscribe itself without deadlock")
        h.check(selfStopHandleStopped,
            "real adapter: callback self-unsubscribe stops late transport handle")

        let parser = GatewaySseParser()
        h.check(parser.feedLine(": heartbeat").isNone(), "SSE parser: comment heartbeat ignored")
        let _ = parser.feedLine("id: boot-real-test:10")
        let _ = parser.feedLine("event: motion_changed")
        let _ = parser.feedLine("data: " + MOTION_EVENT)
        let frame = parser.feedLine("")
        let frameOk = match (frame) {
            case Some(value) => value.event == "motion_changed" && value.data == MOTION_EVENT
            case None => false
        }
        h.check(frameOk, "SSE parser: blank line completes event frame")

        var evilRejected = false
        try {
            let _ = StdHttpGatewayTransport("http://localhost@evil.example")
        } catch (_: Exception) {
            evilRejected = true
        }
        h.check(evilRejected, "real transport: userinfo base URL bypass rejected")
        var pathRejected = false
        try {
            let _ = StdHttpGatewayTransport("http://127.0.0.1:8787/v1")
        } catch (_: Exception) {
            pathRejected = true
        }
        h.check(pathRejected, "real transport: base URL path rejected")

        let logicalBoot = BootstrapContext(
            "{\"physical_devices\":[{\"id\":\"A01\",\"logical_device_id\":\"room_node_01\"}]}",
            ""
        )
        h.check(logicalBoot.facts.default_device_id == "room_node_01",
            "bootstrap: logical_device_id takes priority over asset id")
        let legacyBoot = BootstrapContext("{\"physical_devices\":[{\"id\":\"legacy-node\"}]}", "")
        h.check(legacyBoot.facts.default_device_id == "legacy-node",
            "bootstrap: legacy id remains a compatibility fallback")

        let idsA = RequestIds()
        let idsB = RequestIds()
        let firstA = idsA.next("light")
        let firstB = idsB.next("light")
        h.check(firstA != firstB, "request ids: different instances have different first IDs")
        h.check(idsA.next("light") != firstA, "request ids: instance counter advances")

        runHttpFixture(h)

        return h.summary("RealGatewayAdapter")
    }

    private static func runHttpFixture(h: TestHarness): Unit {
        let baseUrl = getVariable("JBG_TEST_GATEWAY_BASE_URL")
        let token = getVariable("JBG_TEST_GATEWAY_TOKEN")
        match (baseUrl) {
            case Some(url) =>
                match (token) {
                    case Some(secret) =>
                        let adapter = RealGatewayAdapter(baseUrl: url, bearerToken: secret)
                        let upperNoProxy = match (getVariable("NO_PROXY")) {
                            case Some(value) => value.contains("127.0.0.1") && value.contains("localhost")
                            case None => false
                        }
                        h.check(upperNoProxy,
                            "stdx fixture: localhost merged into process no-proxy environment")
                        adapter.requireAgentControlOwner()
                        h.check(true, "stdx fixture: health confirms agent control owner")
                        let snapshot = adapter.getState("room_node_01")
                        h.check(snapshot.device.device_id == "room_node_01",
                            "stdx fixture: localhost GET with Bearer header")

                        var redirectRejected = false
                        try {
                            let _ = adapter.getState("redirect_node")
                        } catch (_: Exception) {
                            redirectRejected = true
                        }
                        h.check(redirectRejected,
                            "stdx fixture: connector rejects redirect to another localhost port")

                        let nonContractSuccess = adapter.setControlMode(
                            "room_node_01", ControlMode.REMOTE, "fixture-http-202")
                        h.check(nonContractSuccess.toJson().contains("\"status\":\"UNKNOWN\""),
                            "stdx fixture: actual HTTP 202 becomes UNKNOWN")

                        var badTokenRejected = false
                        try {
                            let wrong = RealGatewayAdapter(baseUrl: url, bearerToken: "wrong-token")
                            let _ = wrong.getState("room_node_01")
                        } catch (_: Exception) {
                            badTokenRejected = true
                        }
                        h.check(badTokenRejected, "stdx fixture: wrong Bearer token rejected")

                        let counter = AdapterEventCounter()
                        adapter.subscribeEvents("room_node_01", { event: DeviceEvent => counter.record(event) })
                        var waited: Int64 = 0
                        while (counter.count() == 0 && waited < 3000) {
                            sleep(Duration.millisecond * 20)
                            waited += 20
                        }
                        adapter.unsubscribeEvents("room_node_01")
                        h.check(counter.count() >= 1 && counter.lastName() == "motion_changed",
                            "stdx fixture: fragmented SSE event delivered")
                    case None => h.check(true, "stdx fixture: skipped (token env absent)")
                }
            case None => h.check(true, "stdx fixture: skipped (base URL env absent)")
        }
    }
}
