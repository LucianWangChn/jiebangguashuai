// test_product_agent_service.cj —— Cangjie Product Agent 应用边界测试。

package agent.test

import agent.adapter.*
import agent.contract.*
import agent.internal.*
import agent.memory.*
import agent.planner.*
import agent.runtime.*
import agent.service.*

private class ServiceSpyAdapter <: DeviceAdapter {
    private let inner: MockDeviceAdapter = MockDeviceAdapter("room_node_01")
    public var profileReads: Int64 = 0
    public var stateReads: Int64 = 0
    public var admissions: Int64 = 0
    public var lightCommands: Int64 = 0
    public var modeCommands: Int64 = 0

    public init() {}

    public func prepareRemote(): Unit {
        let _ = inner.setControlMode("room_node_01", ControlMode.REMOTE, "service-prepare-remote")
    }

    public func getProfileState(deviceId: String): ProfileDeviceSnapshot {
        profileReads += 1
        return inner.getProfileState(deviceId)
    }

    public func getState(deviceId: String): DeviceSnapshot {
        stateReads += 1
        return inner.getState(deviceId)
    }

    public func getEnvState(deviceId: String): EnvDeviceSnapshot {
        return inner.getEnvState(deviceId)
    }

    public func requireCommandAdmission(): Unit {
        admissions += 1
    }

    public func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult {
        lightCommands += 1
        return inner.setLight(deviceId, power, requestId)
    }

    public func setControlMode(
        deviceId: String, mode: ControlMode, requestId: String
    ): ToolExecutionResult {
        modeCommands += 1
        return inner.setControlMode(deviceId, mode, requestId)
    }

    public func subscribeEvents(deviceId: String, callback: (DeviceEvent) -> Unit): Unit {
        inner.subscribeEvents(deviceId, callback)
    }

    public func unsubscribeEvents(deviceId: String): Unit {
        inner.unsubscribeEvents(deviceId)
    }
}

private class EnvOnlyAdapter <: DeviceAdapter {
    public var envReads: Int64 = 0
    private let snapshot: EnvDeviceSnapshot

    public init() {
        snapshot = EnvDeviceSnapshot(
            EnvDeviceState(
                "env-node", "boot-env", 3, 1000, EnvSensorState(24.5, 55.25)),
            GatewayState(Availability.ONLINE, 15, None)
        )
    }

    public func getProfileState(deviceId: String): ProfileDeviceSnapshot {
        if (deviceId != "env-node") {
            throw ContractError("unknown env device")
        }
        return ProfileDeviceSnapshot.Environment(snapshot)
    }

    public func getState(deviceId: String): DeviceSnapshot {
        let _ = deviceId
        throw ContractError("environment profile is not lighting")
    }

    public func getEnvState(deviceId: String): EnvDeviceSnapshot {
        if (deviceId != "env-node") {
            throw ContractError("unknown env device")
        }
        envReads += 1
        return snapshot
    }

    public func requireCommandAdmission(): Unit { () }

    public func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult {
        let _ = deviceId
        let _ = power
        let _ = requestId
        throw ContractError("environment profile has no commands")
    }

    public func setControlMode(
        deviceId: String, mode: ControlMode, requestId: String
    ): ToolExecutionResult {
        let _ = deviceId
        let _ = mode
        let _ = requestId
        throw ContractError("environment profile has no commands")
    }

    public func subscribeEvents(deviceId: String, callback: (DeviceEvent) -> Unit): Unit {
        let _ = deviceId
        let _ = callback
        ()
    }
    public func unsubscribeEvents(deviceId: String): Unit {
        let _ = deviceId
        ()
    }
}

private class UncertainActionAdapter <: DeviceAdapter {
    public var stateReads: Int64 = 0
    public var lightCommands: Int64 = 0

    public init() {}

    private func initial(): DeviceSnapshot {
        return DeviceSnapshot(
            DeviceState(
                "room_node_01", "boot-uncertain", 1, 100,
                SensorState(false, true),
                ActuatorState(LightState(LightReportedState(Power.OFF))),
                ControlMode.REMOTE
            ),
            GatewayState(Availability.ONLINE, 5, None)
        )
    }

    public func getProfileState(deviceId: String): ProfileDeviceSnapshot {
        return ProfileDeviceSnapshot.Lighting(getState(deviceId))
    }

    public func getState(deviceId: String): DeviceSnapshot {
        let _ = deviceId
        stateReads += 1
        if (stateReads > 1) {
            throw ContractError("simulated final readback failure")
        }
        return initial()
    }

    public func getEnvState(deviceId: String): EnvDeviceSnapshot {
        let _ = deviceId
        throw ContractError("not an environment profile")
    }

    public func requireCommandAdmission(): Unit { () }

    public func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult {
        let _ = deviceId
        let _ = power
        lightCommands += 1
        return ToolExecutionResult.Unknown(
            ToolExecutionUnknown(requestId, ToolTimeoutError("simulated uncertain POST")))
    }

    public func setControlMode(
        deviceId: String, mode: ControlMode, requestId: String
    ): ToolExecutionResult {
        let _ = deviceId
        let _ = mode
        let _ = requestId
        throw ContractError("setControlMode should not be called")
    }

    public func subscribeEvents(deviceId: String, callback: (DeviceEvent) -> Unit): Unit {
        let _ = deviceId
        let _ = callback
        ()
    }
    public func unsubscribeEvents(deviceId: String): Unit {
        let _ = deviceId
        ()
    }
}

public class ProductAgentServiceTests {
    public static func run(): Int64 {
        let h = TestHarness()
        println("========== Product Agent Service ==========")

        let adapter = ServiceSpyAdapter()
        let app = ProductAgentApplication(adapter)
        let command = "{\"request_id\":\"ui-1\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"开灯\"}"
        let pending = app.submitJson(command)
        h.check(pending.status == 202 && pending.body.contains("PENDING_AUTHORIZATION"),
            "service: physical action waits for authorization")
        h.check(adapter.admissions == 0 && adapter.lightCommands == 0 && adapter.modeCommands == 0,
            "service: unapproved action does not touch Gateway Adapter")

        let mismatch = app.authorizeJson(
            "{\"request_id\":\"ui-1\",\"approved\":true,\"principal\":\"other-user\"}")
        h.check(mismatch.status == 403 && adapter.lightCommands == 0,
            "service: principal mismatch cannot execute")

        let approved = app.authorizeJson(
            "{\"request_id\":\"ui-1\",\"approved\":true,\"principal\":\"harmony-user\"}")
        h.check(approved.status == 200 && approved.body.contains("\"status\":\"SUCCESS\""),
            "service: approved action completes Planner/Tool/readback")
        h.check(adapter.admissions == 1 && adapter.modeCommands == 1 && adapter.lightCommands == 1,
            "service: approved action invokes admission and each command once")

        let duplicateApproval = app.authorizeJson(
            "{\"request_id\":\"ui-1\",\"approved\":true,\"principal\":\"harmony-user\"}")
        h.check(duplicateApproval.body.contains("\"status\":\"SUCCESS\"") &&
            adapter.lightCommands == 1 && adapter.modeCommands == 1,
            "service: duplicate authorization is idempotent")

        let duplicateRequest = app.submitJson(command)
        h.check(duplicateRequest.body.contains("\"status\":\"SUCCESS\"") && adapter.lightCommands == 1,
            "service: same request_id and content returns cached task")
        let conflict = app.submitJson(
            "{\"request_id\":\"ui-1\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"关灯\"}")
        h.check(conflict.status == 409 && conflict.body.contains("REQUEST_ID_CONFLICT"),
            "service: same request_id with different content conflicts")

        let deniedPending = app.submitJson(
            "{\"request_id\":\"ui-deny\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"关灯\"}")
        let beforeDeny = adapter.lightCommands
        let denied = app.authorizeJson(
            "{\"request_id\":\"ui-deny\",\"approved\":false,\"principal\":\"harmony-user\"}")
        h.check(deniedPending.status == 202 && denied.body.contains("\"status\":\"DENIED\"") &&
            adapter.lightCommands == beforeDeny,
            "service: denied action never invokes command Tool")

        let rawGateway = app.submitJson(
            "{\"schema_version\":\"0.1-rc1\",\"type\":\"command\"," +
            "\"request_id\":\"raw-1\",\"device_id\":\"room_node_01\"," +
            "\"command\":\"set_light\",\"args\":{\"power\":\"ON\"}}")
        h.check(rawGateway.status == 400 && rawGateway.body.contains("INVALID_REQUEST"),
            "service: raw Gateway Command shape rejected")

        let read = app.submitJson(
            "{\"request_id\":\"ui-read\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"查看状态\"}")
        h.check(read.status == 200 && read.body.contains("\"profile\":\"lighting\"") &&
            adapter.profileReads == 1,
            "service: read request goes through generic snapshot Tool")

        let beforeNegatedAdmissions = adapter.admissions
        let beforeNegatedLight = adapter.lightCommands
        let beforeNegatedMode = adapter.modeCommands
        let negated = app.submitJson(
            "{\"request_id\":\"ui-negated\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"不要开灯\"}")
        h.check(negated.status == 200 && negated.body.contains("\"status\":\"NEEDS_INPUT\"") &&
            adapter.admissions == beforeNegatedAdmissions &&
            adapter.lightCommands == beforeNegatedLight && adapter.modeCommands == beforeNegatedMode,
            "service: negated action fails closed without admission or commands")

        let beforeQuestionLight = adapter.lightCommands
        let beforeQuestionMode = adapter.modeCommands
        let question = app.submitJson(
            "{\"request_id\":\"ui-question\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"灯开了吗\"}")
        h.check(question.status == 200 && question.body.contains("\"status\":\"SUCCESS\"") &&
            question.body.contains("\"profile\":\"lighting\"") &&
            adapter.lightCommands == beforeQuestionLight && adapter.modeCommands == beforeQuestionMode,
            "service: lighting question reads snapshot and never executes a command")

        let modeAdapter = ServiceSpyAdapter()
        modeAdapter.prepareRemote()
        let modeApp = ProductAgentApplication(modeAdapter)
        let modePending = modeApp.submitJson(
            "{\"request_id\":\"ui-mode-auto\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"将灯光控制模式切换为 AUTO\"}")
        let modeApproved = modeApp.authorizeJson(
            "{\"request_id\":\"ui-mode-auto\",\"approved\":true," +
            "\"principal\":\"harmony-user\"}")
        h.check(modePending.status == 202 && modeApproved.status == 200 &&
            modeApproved.body.contains("\"status\":\"SUCCESS\"") &&
            modeApproved.body.contains("\"control_mode\":\"AUTO\"") &&
            modeAdapter.admissions == 1 && modeAdapter.modeCommands == 1 &&
            modeAdapter.lightCommands == 0,
            "service: Harmony AUTO text executes Planner mode graph and verified readback")

        let invalidExplicitAdapter = ServiceSpyAdapter()
        let invalidPolicy = AutonomyPolicy()
        invalidPolicy.allow("room_node_01")
        var invalidRejected = false
        try {
            let _ = AgentRuntime.run(
                invalidExplicitAdapter,
                InputClass.ExplicitCommand,
                "对灯执行未注册动作",
                "room_node_01",
                invalidPolicy,
                MemoryPipeline()
            )
        } catch (e: ContractError) {
            invalidRejected = e.message.contains("exact registered action")
        }
        h.check(invalidRejected && invalidExplicitAdapter.lightCommands == 0 &&
            invalidExplicitAdapter.modeCommands == 0,
            "planner: unparsed ExplicitCommand never defaults to ON")

        let beforeUnsupported = adapter.lightCommands
        let unsupported = app.submitJson(
            "{\"request_id\":\"ui-unsupported\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"打开空调\"}")
        h.check(unsupported.body.contains("\"status\":\"NEEDS_INPUT\"") &&
            adapter.lightCommands == beforeUnsupported,
            "service: unsupported actuator request cannot be misrouted to lighting")

        let envAdapter = EnvOnlyAdapter()
        let envApp = ProductAgentApplication(envAdapter)
        let envRead = envApp.submitJson(
            "{\"request_id\":\"env-read\",\"device_id\":\"env-node\"," +
            "\"principal\":\"harmony-user\",\"text\":\"读取温湿度\"}")
        h.check(envRead.body.contains("\"profile\":\"environment\"") &&
            envRead.body.contains("0.2-env-draft1") && envAdapter.envReads == 1,
            "service: get_env_state is registered and calls Env Adapter")

        let uncertainAdapter = UncertainActionAdapter()
        let uncertainApp = ProductAgentApplication(uncertainAdapter)
        let _ = uncertainApp.submitJson(
            "{\"request_id\":\"ui-unknown\",\"device_id\":\"room_node_01\"," +
            "\"principal\":\"harmony-user\",\"text\":\"开灯\"}")
        let uncertain = uncertainApp.authorizeJson(
            "{\"request_id\":\"ui-unknown\",\"approved\":true," +
            "\"principal\":\"harmony-user\"}")
        h.check(uncertain.body.contains("\"status\":\"UNKNOWN\"") &&
            uncertainAdapter.lightCommands == 1,
            "service: uncertain POST plus failed readback remains UNKNOWN")

        return h.summary("ProductAgentService")
    }
}
