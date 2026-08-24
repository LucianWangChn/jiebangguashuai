// mock_adapter.cj —— MockDeviceAdapter（agent.adapter 包）
//
// 模拟 WS63 固件 + PIR + 光敏 + RGB 灯在 Device Contract v0.1-rc1 下的行为。
//
// 模拟范围（契约第 17 节 + 任务要求）：
//   1. AUTO 规则：motion_detected && !is_bright → light=ON，否则 OFF。
//      传感器变化立即触发重算（响应 < 500ms），并保留每 500ms 的周期巡检；
//   2. AUTO 模式下 set_light → FAILED / MODE_CONFLICT；
//   3. REMOTE 模式下 set_light 直接执行；
//   4. 模式切换语义（契约 8.3）：
//        AUTO→REMOTE：保留当时的 reported.power；
//        REMOTE→AUTO：立即按当前传感器重算并更新 reported.power；
//   5. request_id 幂等（契约 14.1）：
//        同 ID + 同内容 → 返回第一次执行产生的原结果（不重复执行）；
//        同 ID + 不同内容 → FAILED / REQUEST_ID_CONFLICT；
//   6. 可配置网络延迟；延迟 > 5s 时命令结果按 Tool 侧超时返回 UNKNOWN
//      （契约 13.1/14.2：超时不是 FAILED；命令本身已执行，状态已变化，
//       UNKNOWN 后应通过 get_state 重确认）；
//   7. 状态变化立即上报 + 每 5 秒心跳（DeviceState 推送，契约第 6 节；
//      Gateway 据此计算 ONLINE/STALE/OFFLINE，契约第 5 节）；
//   8. 变化同时生成规范化 DeviceEvent（契约第 7 节）。
//
// 线程模型：每台设备两个后台线程（AUTO 巡检 / 心跳，本地固件行为）。
// 全部状态访问由设备内 Mutex 保护；订阅回调在锁外调用（防止重入死锁）。
//
// 约定（Mock 简化，已在代码中注明）：
//   - 超时（延迟 > 5s）按 Tool 侧 5s 超时快速返回 UNKNOWN，不实际等待 5 秒；
//   - 幂等台账缓存「本次实际返回的结果」（含超时的 UNKNOWN）；
//   - 重启清空幂等台账（固件内存态），boot_id 变化、seq 重新开始。

package agent.adapter

import agent.contract.*
import agent.internal.*
import std.collection.*
import std.sync.*
import std.time.*

/// 幂等台账条目：首次处理的 request_id、命令内容指纹与返回结果。
class LedgerEntry {
    public let request_id: String
    public let fingerprint: String
    public let result: ToolExecutionResult

    public init(request_id: String, fingerprint: String, result: ToolExecutionResult) {
        this.request_id = request_id
        this.fingerprint = fingerprint
        this.result = result
    }
}

/// 命令处理计划：在锁内规划，锁外执行延迟与投递。
enum CmdPlan {
    /// 幂等重放：直接返回缓存结果（不执行、无延迟）。
    | Replay(ToolExecutionResult)
    /// 同 request_id 不同命令内容：拒绝（请求方 request_id）。
    | Conflict(String)
    /// 设备明确离线：Tool 层快速失败（请求方 request_id）。
    | Offline(String)
    /// 设备响应：结果 + 响应应经过的网络延迟(ms) + 待投递消息。
    | Respond(ToolExecutionResult, Int64, ArrayList<MockPush>)
}

/// Mock 固件内部推送。DeviceState 仅刷新可用性模拟，不暴露给 Agent。
enum MockPush {
    | State(DeviceState)
    | Event(DeviceEvent)
}

/// 单台模拟设备：WS63 固件 + PIR + 光敏 + RGB 灯。
/// public：结果构造静态方法（successLightResult / failedResult / ...）供 Agent 运行时与测试复用。
public class MockDevice {
    public let device_id: String

    // ---- 物理 / 固件状态（全部在 mutex 保护下访问）----
    private var motion: Bool = false
    private var bright: Bool = true
    private var power: Power = Power.OFF
    private var mode: ControlMode = ControlMode.AUTO
    private var online: Bool = true
    private var networkDelayMs: Int64 = 0

    // ---- 运行时 ----
    private var boot_id: String
    private var bootCount: Int64 = 0
    private var seq: Int64 = 0
    private var bootInstant: MonoTime
    private var lastStateAt: MonoTime
    private var subscribed: Bool = false
    private var callback: Option<(DeviceEvent) -> Unit> = None
    private var running: Bool = true
    private let mutex: Mutex
    private var ledger: ArrayList<LedgerEntry> = ArrayList<LedgerEntry>()

    // ---- 契约常量 ----
    private static let AUTO_PERIOD_MS: Int64 = 500
    private static let HEARTBEAT_PERIOD_MS: Int64 = 5000
    private static let COMMAND_RESULT_TIMEOUT_MS: Int64 = 5000
    private static let STALE_AFTER_MS: Int64 = 15000

    public init(deviceId: String) {
        device_id = deviceId
        mutex = Mutex()
        bootInstant = MonoTime.now()
        lastStateAt = MonoTime.now()
        boot_id = "mock-${deviceId}-b${bootCount}"
        // 所有成员初始化完成后启动后台固件循环（本地 AUTO 巡检 / 心跳）
        start()
    }

    /// 启动后台固件循环。仅可在构造完成后调用。
    private func start(): Unit {
        spawn { autoLoopRun() }
        spawn { heartbeatRun() }
        ()
    }

    // ------------------------------------------------------------------
    // 状态查询
    // ------------------------------------------------------------------

    /// getState：返回设备状态 + Gateway 可用性（不消耗 seq，不更新 lastStateAt）。
    public func getState(): DeviceSnapshot {
        mutex.lock()
        try {
            return DeviceSnapshot(buildState(seq), buildGateway())
        } finally {
            mutex.unlock()
        }
    }

    // ------------------------------------------------------------------
    // 命令执行
    // ------------------------------------------------------------------

    public func setLight(power: Power, requestId: String): ToolExecutionResult {
        var plan: CmdPlan
        mutex.lock()
        try {
            plan = planSetLight(power, requestId)
        } finally {
            mutex.unlock()
        }
        return runPlan(plan)
    }

    public func setControlMode(mode: ControlMode, requestId: String): ToolExecutionResult {
        var plan: CmdPlan
        mutex.lock()
        try {
            plan = planSetControlMode(mode, requestId)
        } finally {
            mutex.unlock()
        }
        return runPlan(plan)
    }

    // ------------------------------------------------------------------
    // 订阅
    // ------------------------------------------------------------------

    /// 订阅事件；订阅成功时仍在内部刷新一次状态时间，但不向 Agent 暴露状态心跳。
    public func subscribeEvents(callback: (DeviceEvent) -> Unit): Unit {
        var msgs = ArrayList<MockPush>()
        mutex.lock()
        try {
            this.callback = Some(callback)
            subscribed = true
            msgs.add(MockPush.State(pushState()))
        } finally {
            mutex.unlock()
        }
        deliverAll(msgs)
    }

    public func unsubscribeEvents(): Unit {
        mutex.lock()
        try {
            subscribed = false
            callback = None
        } finally {
            mutex.unlock()
        }
    }

    // ------------------------------------------------------------------
    // 测试辅助（模拟物理世界 / 链路）
    // ------------------------------------------------------------------

    /// 模拟 PIR 触发变化；AUTO 模式下立即按规则重算灯。
    public func simulateMotionDetected(v: Bool): Unit {
        var msgs = ArrayList<MockPush>()
        mutex.lock()
        try {
            if (v == motion) {
                return
            }
            let from = motion
            motion = v
            msgs.add(MockPush.Event(DeviceEvent.MotionChanged(MotionChangedEvent(
                device_id, boot_id, nextSeq(), uptimeMs(), BoolChange(from, v)))))
            if (mode == ControlMode.AUTO) {
                applyAutoRule(msgs)
            }
            msgs.add(MockPush.State(pushState()))
        } finally {
            mutex.unlock()
        }
        deliverAll(msgs)
    }

    /// 模拟光敏明暗变化；AUTO 模式下立即按规则重算灯。
    public func simulateBrightness(v: Bool): Unit {
        var msgs = ArrayList<MockPush>()
        mutex.lock()
        try {
            if (v == bright) {
                return
            }
            let from = bright
            bright = v
            msgs.add(MockPush.Event(DeviceEvent.BrightnessChanged(BrightnessChangedEvent(
                device_id, boot_id, nextSeq(), uptimeMs(), BoolChange(from, v)))))
            if (mode == ControlMode.AUTO) {
                applyAutoRule(msgs)
            }
            msgs.add(MockPush.State(pushState()))
        } finally {
            mutex.unlock()
        }
        deliverAll(msgs)
    }

    /// 模拟设备重启：boot_id 变化、seq 归零、模式回 AUTO、灯按 AUTO 规则初始化、
    /// 幂等台账清空、网络延迟复位；传感器保持当前模拟的物理输入。
    public func simulateDeviceReboot(): Unit {
        var msgs = ArrayList<MockPush>()
        mutex.lock()
        try {
            bootCount += 1
            boot_id = "mock-${device_id}-b${bootCount}"
            seq = 0
            bootInstant = MonoTime.now()
            mode = ControlMode.AUTO
            power = if (motion && !bright) { Power.ON } else { Power.OFF }
            ledger = ArrayList<LedgerEntry>()
            networkDelayMs = 0
            lastStateAt = MonoTime.now()
            msgs.add(MockPush.State(pushState()))
        } finally {
            mutex.unlock()
        }
        deliverAll(msgs)
    }

    /// 配置模拟网络延迟（毫秒）。<=0 表示无延迟；>5000 使命令结果按超时返回 UNKNOWN。
    public func simulateNetworkDelay(ms: Int64): Unit {
        mutex.lock()
        try {
            networkDelayMs = if (ms < 0) { 0 } else { ms }
        } finally {
            mutex.unlock()
        }
    }

    /// 模拟设备断连：状态不再推送，命令快速失败（DEVICE_OFFLINE），可用性=OFFLINE。
    public func simulateOffline(): Unit {
        mutex.lock()
        try {
            online = false
        } finally {
            mutex.unlock()
        }
    }

    /// 模拟设备恢复连接：立即推送一次新鲜状态。
    public func simulateOnline(): Unit {
        var msgs = ArrayList<MockPush>()
        mutex.lock()
        try {
            online = true
            msgs.add(MockPush.State(pushState()))
        } finally {
            mutex.unlock()
        }
        deliverAll(msgs)
    }

    // ------------------------------------------------------------------
    // 后台固件循环
    // ------------------------------------------------------------------

    /// 本地 AUTO 巡检：每 500ms 按规则重算灯（传感器变化已事件驱动触发，
    /// 此处兜底，保证规则在 500ms 内至少被检查一次）。
    private func autoLoopRun(): Unit {
        while (running) {
            sleep(AUTO_PERIOD_MS * Duration.millisecond)
            var msgs = ArrayList<MockPush>()
            mutex.lock()
            try {
                if (mode == ControlMode.AUTO) {
                    applyAutoRule(msgs)
                }
            } finally {
                mutex.unlock()
            }
            deliverAll(msgs)
        }
    }

    /// 心跳：每 5 秒推送一次 DeviceState（即使状态无变化，契约第 6 节）。
    private func heartbeatRun(): Unit {
        while (running) {
            sleep(HEARTBEAT_PERIOD_MS * Duration.millisecond)
            var msgs = ArrayList<MockPush>()
            mutex.lock()
            try {
                if (online) {
                    msgs.add(MockPush.State(pushState()))
                }
            } finally {
                mutex.unlock()
            }
            deliverAll(msgs)
        }
    }

    // ------------------------------------------------------------------
    // 规划（锁内）与执行（锁外）
    // ------------------------------------------------------------------

    /// 锁内调用：规划 set_light。
    private func planSetLight(power: Power, requestId: String): CmdPlan {
        let fp = MockDevice.lightFingerprint(power)
        match (findLedger(requestId)) {
            case Some(entry) =>
                if (entry.fingerprint == fp) {
                    return CmdPlan.Replay(entry.result)
                }
                return CmdPlan.Conflict(requestId)
            case None => ()
        }
        if (!online) {
            return CmdPlan.Offline(requestId)
        }

        var msgs = ArrayList<MockPush>()
        var actual: ToolExecutionResult
        if (mode == ControlMode.AUTO) {
            // 行为 2：AUTO 模式下 set_light → FAILED / MODE_CONFLICT（不执行、无事件）
            actual = MockDevice.failedResult(requestId, DeviceErrorCode.MODE_CONFLICT,
                "set_light is not allowed while control_mode=AUTO")
        } else {
            // 行为 3：REMOTE 模式下直接执行
            if (!(power == this.power)) {
                let from = this.power
                this.power = power
                msgs.add(MockPush.Event(DeviceEvent.LightReportedChanged(LightReportedChangedEvent(
                    device_id, boot_id, nextSeq(), uptimeMs(),
                    Some(CausedBy.Request(requestId)), PowerChange(from, power)))))
                msgs.add(MockPush.State(pushState()))
            }
            actual = MockDevice.successLightResult(requestId, power)
        }

        if (networkDelayMs > COMMAND_RESULT_TIMEOUT_MS) {
            // 行为 6：结果无法在 5s 内到达 → 按 Tool 侧超时返回 UNKNOWN；
            // 命令本身已执行（状态变化与事件已产生）
            let delivered = MockDevice.unknownResult(requestId)
            ledger.add(LedgerEntry(requestId, fp, delivered))
            return CmdPlan.Respond(delivered, 0, msgs)
        }
        ledger.add(LedgerEntry(requestId, fp, actual))
        return CmdPlan.Respond(actual, networkDelayMs, msgs)
    }

    /// 锁内调用：规划 set_control_mode（含契约 8.3 模式切换语义）。
    private func planSetControlMode(mode: ControlMode, requestId: String): CmdPlan {
        let fp = MockDevice.modeFingerprint(mode)
        match (findLedger(requestId)) {
            case Some(entry) =>
                if (entry.fingerprint == fp) {
                    return CmdPlan.Replay(entry.result)
                }
                return CmdPlan.Conflict(requestId)
            case None => ()
        }
        if (!online) {
            return CmdPlan.Offline(requestId)
        }

        var msgs = ArrayList<MockPush>()
        var actual: ToolExecutionResult
        if (mode == this.mode) {
            // 目标模式与当前一致：成功但无变化、无事件
            actual = MockDevice.successModeResult(requestId, mode)
        } else {
            let from = this.mode
            this.mode = mode
            msgs.add(MockPush.Event(DeviceEvent.ControlModeChanged(ControlModeChangedEvent(
                device_id, boot_id, nextSeq(), uptimeMs(),
                Some(CausedBy.Request(requestId)), ControlModeChange(from, mode)))))
            if (mode == ControlMode.AUTO) {
                // REMOTE→AUTO：立即按当前传感器重算灯（契约 8.3）
                applyAutoRule(msgs)
            }
            // AUTO→REMOTE：保留当时的 reported.power（不重算）
            msgs.add(MockPush.State(pushState()))
            actual = MockDevice.successModeResult(requestId, mode)
        }

        if (networkDelayMs > COMMAND_RESULT_TIMEOUT_MS) {
            let delivered = MockDevice.unknownResult(requestId)
            ledger.add(LedgerEntry(requestId, fp, delivered))
            return CmdPlan.Respond(delivered, 0, msgs)
        }
        ledger.add(LedgerEntry(requestId, fp, actual))
        return CmdPlan.Respond(actual, networkDelayMs, msgs)
    }

    /// 锁外调用：按计划执行网络延迟、投递消息并返回结果。
    private func runPlan(plan: CmdPlan): ToolExecutionResult {
        match (plan) {
            case CmdPlan.Replay(r) =>
                return r
            case CmdPlan.Conflict(requestId) =>
                return MockDevice.failedResult(requestId, DeviceErrorCode.REQUEST_ID_CONFLICT,
                    "request_id '${requestId}' was already used with different command content")
            case CmdPlan.Offline(requestId) =>
                return MockDevice.failedToolResult(requestId, ToolErrorCode.DEVICE_OFFLINE,
                    "device '${device_id}' is offline")
            case CmdPlan.Respond(result, delayMs, msgs) =>
                if (delayMs > 0) {
                    sleep(delayMs * Duration.millisecond)
                }
                deliverAll(msgs)
                return result
        }
    }

    // ------------------------------------------------------------------
    // 内部工具（均在锁内调用，除非注明）
    // ------------------------------------------------------------------

    /// 锁内调用：按 AUTO 规则重算灯；若变化则生成事件并推送状态。
    private func applyAutoRule(msgs: ArrayList<MockPush>) {
        let target = if (motion && !bright) { Power.ON } else { Power.OFF }
        if (!(target == power)) {
            let from = power
            power = target
            msgs.add(MockPush.Event(DeviceEvent.LightReportedChanged(LightReportedChangedEvent(
                device_id, boot_id, nextSeq(), uptimeMs(),
                Some(CausedBy.LocalAuto), PowerChange(from, target)))))
            msgs.add(MockPush.State(pushState()))
        }
    }

    /// 锁内调用：构造一次状态推送（消耗 seq，更新 lastStateAt）。
    private func pushState(): DeviceState {
        lastStateAt = MonoTime.now()
        return buildState(nextSeq())
    }

    /// 锁内调用：按当前值构造 DeviceState（指定 seq）。
    private func buildState(seq: Int64): DeviceState {
        return DeviceState(
            device_id,
            boot_id,
            seq,
            uptimeMs(),
            SensorState(motion, bright),
            ActuatorState(LightState(LightReportedState(power))),
            mode
        )
    }

    /// 锁内调用：按 lastStateAt 计算 Gateway 可用性（契约第 5 节）。
    private func buildGateway(): GatewayState {
        let age = (MonoTime.now() - lastStateAt).toMilliseconds()
        if (!online) {
            return GatewayState(Availability.OFFLINE, age, None)
        }
        if (age <= STALE_AFTER_MS) {
            return GatewayState(Availability.ONLINE, age, None)
        }
        return GatewayState(Availability.STALE, age, None)
    }

    private func findLedger(requestId: String): Option<LedgerEntry> {
        for (e in ledger) {
            if (e.request_id == requestId) {
                return Some(e)
            }
        }
        return None
    }

    /// 锁外调用：按订阅与在线状态投递消息。回调绝不在锁内执行（防止重入死锁）。
    private func deliverAll(msgs: ArrayList<MockPush>) {
        if (msgs.size == 0 || !subscribed || !online) {
            return
        }
        match (callback) {
            case Some(cb) =>
                for (m in msgs) {
                    match (m) {
                        case MockPush.Event(event) => cb(event)
                        case MockPush.State(_) => ()
                    }
                }
            case None => ()
        }
    }

    private func nextSeq(): Int64 {
        seq += 1
        return seq
    }

    private func uptimeMs(): Int64 {
        return (MonoTime.now() - bootInstant).toMilliseconds()
    }

    // ------------------------------------------------------------------
    // 结果构造与指纹（静态，供 MockDevice 与 MockDeviceAdapter 共用）
    // ------------------------------------------------------------------

    public static func successLightResult(requestId: String, power: Power): ToolExecutionResult {
        return ToolExecutionResult.Success(ToolExecutionSuccess(requestId,
            ToolSuccessPayload(ToolReportedPayload(Some(LightReportedState(power)), None))))
    }

    public static func successModeResult(requestId: String, mode: ControlMode): ToolExecutionResult {
        return ToolExecutionResult.Success(ToolExecutionSuccess(requestId,
            ToolSuccessPayload(ToolReportedPayload(None, Some(mode)))))
    }

    public static func failedResult(requestId: String, code: DeviceErrorCode, message: String): ToolExecutionResult {
        return ToolExecutionResult.Failed(ToolExecutionFailed(requestId,
            ToolFailedError.Device(DeviceError(code, message))))
    }

    public static func failedToolResult(requestId: String, code: ToolErrorCode, message: String): ToolExecutionResult {
        return ToolExecutionResult.Failed(ToolExecutionFailed(requestId,
            ToolFailedError.Tool(ToolError(code, message))))
    }

    public static func unknownResult(requestId: String): ToolExecutionResult {
        return ToolExecutionResult.Unknown(ToolExecutionUnknown(requestId,
            ToolTimeoutError("No command_result received within 5 seconds")))
    }

    public static func lightFingerprint(power: Power): String {
        return "set_light:power=${power.toString()}"
    }

    public static func modeFingerprint(mode: ControlMode): String {
        return "set_control_mode:mode=${mode.toString()}"
    }
}

/// MockDeviceAdapter：单设备 Mock，实现 DeviceAdapter，并暴露测试辅助方法。
public class MockDeviceAdapter <: DeviceAdapter {
    public let device_id: String
    private let device: MockDevice

    /// 构造单设备 Mock。
    public init(deviceId: String) {
        device_id = deviceId
        device = MockDevice(deviceId)
    }

    public func getProfileState(deviceId: String): ProfileDeviceSnapshot {
        return ProfileDeviceSnapshot.Lighting(getState(deviceId))
    }

    public func getState(deviceId: String): DeviceSnapshot {
        ensureKnown(deviceId)
        return device.getState()
    }

    public func getEnvState(deviceId: String): EnvDeviceSnapshot {
        ensureKnown(deviceId)
        throw ContractError("mock device '${deviceId}' uses the lighting profile")
    }

    public func requireCommandAdmission(): Unit {
        ()
    }

    public func setLight(deviceId: String, power: Power, requestId: String): ToolExecutionResult {
        if (deviceId == device_id) {
            return device.setLight(power, requestId)
        }
        return MockDevice.failedResult(requestId, DeviceErrorCode.UNKNOWN_DEVICE,
            "unknown device '${deviceId}'")
    }

    public func setControlMode(deviceId: String, mode: ControlMode, requestId: String): ToolExecutionResult {
        if (deviceId == device_id) {
            return device.setControlMode(mode, requestId)
        }
        return MockDevice.failedResult(requestId, DeviceErrorCode.UNKNOWN_DEVICE,
            "unknown device '${deviceId}'")
    }

    public func subscribeEvents(deviceId: String, callback: (DeviceEvent) -> Unit): Unit {
        ensureKnown(deviceId)
        device.subscribeEvents(callback)
    }

    public func unsubscribeEvents(deviceId: String): Unit {
        ensureKnown(deviceId)
        device.unsubscribeEvents()
    }

    // ---- 测试辅助（作用于本适配器的唯一设备）----

    public func simulateMotionDetected(v: Bool): Unit {
        device.simulateMotionDetected(v)
    }

    public func simulateBrightness(v: Bool): Unit {
        device.simulateBrightness(v)
    }

    public func simulateDeviceReboot(): Unit {
        device.simulateDeviceReboot()
    }

    public func simulateNetworkDelay(ms: Int64): Unit {
        device.simulateNetworkDelay(ms)
    }

    public func simulateOffline(): Unit {
        device.simulateOffline()
    }

    public func simulateOnline(): Unit {
        device.simulateOnline()
    }

    private func ensureKnown(deviceId: String): Unit {
        if (deviceId != device_id) {
            throw ContractError("unknown device '${deviceId}' (mock manages '${device_id}')")
        }
    }
}
