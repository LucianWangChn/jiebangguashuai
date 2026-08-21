// test_scenario_c.cj —— 场景 C：事件驱动 motion_changed 自动化测试（agent.test 包）
//
// 对应 DEVICE_CONTRACT.md 第 18 节场景 C：
//   motion_changed: false→true → Agent 被事件唤醒 → get_state → 判断新鲜度 →
//   读 motion_detected + is_bright → 根据授权/策略规划动作 → 必要时切 REMOTE →
//   set_light → 验证 reported 结果。
//
// 主路径前置（任务要求）：REMOTE, light=OFF, motion=false, bright=false。
// 变体 C1：未授权 → 记录不执行（NoOp）。
// 变体 C2：状态 STALE → 不执行（NoOp）。

package agent.test

import agent.contract.*
import agent.adapter.*
import agent.planner.*

/// 场景 C 全部断言（主路径 + 变体 C1/C2）；返回失败数（0 = 通过）。
public class ScenarioCTests {
    public static func run(): Int64 {
        let h = TestHarness()
        println("========== 场景 C：事件驱动 motion_changed ==========")
        let DEV = "room_node_01"

        // ---- 主路径前置：REMOTE / light=OFF / motion=false / bright=false ----
        let fx = Fixture(DEV, true)
        let adapter = fx.adapter
        adapter.simulateBrightness(false) // bright=false（AUTO：motion=false → 灯 OFF）
        let _ = adapter.setControlMode(DEV, ControlMode.REMOTE, "c-main-mode") // AUTO→REMOTE 保留 OFF
        let _ = adapter.setLight(DEV, Power.OFF, "c-main-off") // 确保 light=OFF
        let pre = adapter.getState(DEV)
        h.check(pre.gateway.availability == Availability.ONLINE, "C: 前置 gateway=ONLINE")
        h.check(pre.device.control_mode == ControlMode.REMOTE, "C: 前置 mode=REMOTE")
        h.check(pre.device.actuators.light.reported.power == Power.OFF, "C: 前置 light=OFF")
        h.check(!pre.device.sensors.motion_detected, "C: 前置 motion=false")
        h.check(!pre.device.sensors.is_bright, "C: 前置 bright=false")

        // ---- 事件唤醒：simulateMotionDetected(true) → motion_changed ----
        let cap = TestEventCapture()
        adapter.subscribeEvents(DEV, { msg => cap.record(msg) })
        adapter.simulateMotionDetected(true) // REMOTE：本地规则不动作，灯保持 OFF
        let ev = cap.lastByName("motion_changed")
        h.check(ev.isSome(), "C: 捕获 motion_changed 事件")
        var toTrue = false
        var outcome: RunOutcome = RunOutcome.Aborted("event not captured")
        match (ev) {
            case Some(e) =>
                match (e) {
                    case DeviceEvent.MotionChanged(m) => toTrue = m.data.to
                    case _ => ()
                }
                // 事件唤醒 → get_state → 决策 → 必要时切 REMOTE → set_light → 验证
                let run = TestUtils.runEvent(adapter, e, DEV, fx.policy, fx.memory)
                outcome = run.ctx.outcome
                h.check(TestUtils.sameIds(TestUtils.stepIds(run.graph),
                    ["check_authorization", "get_state", "decide_motion", "ensure_remote", "set_light", "verify_light"]),
                    "C: 事件任务图 6 步（授权→状态→决策→模式→执行→验证）")
                h.check(TestUtils.traceHas(run.ctx, "set_light(ON) -> SUCCESS"), "C: set_light(ON) 命令成功")
                h.check(TestUtils.traceHas(run.ctx, "验证：reported.power=ON"), "C: 回读验证 reported.power=ON")
            case None => ()
        }
        h.check(toTrue, "C: motion_changed data.to=true")
        h.check(TestUtils.isCompleted(outcome), "C: 事件驱动执行 → Completed")
        let post = adapter.getState(DEV)
        h.check(post.gateway.availability == Availability.ONLINE, "C: 结果 gateway=ONLINE")
        h.check(post.device.actuators.light.reported.power == Power.ON, "C: 结果 reported.power=ON（Agent 自治开灯）")
        h.check(post.device.control_mode == ControlMode.REMOTE, "C: 结果 mode=REMOTE")
        println()

        // ---- 变体 C1：未授权 → 记录不执行 ----
        println("-------- 变体 C1：未授权 → 记录不执行 --------")
        let fxC1 = Fixture(DEV, false) // 未授权（policy 名单为空）
        let adapterC1 = fxC1.adapter
        adapterC1.simulateBrightness(false)
        let _ = adapterC1.setControlMode(DEV, ControlMode.REMOTE, "c1-mode")
        let _ = adapterC1.setLight(DEV, Power.OFF, "c1-off")
        let capC1 = TestEventCapture()
        adapterC1.subscribeEvents(DEV, { msg => capC1.record(msg) })
        adapterC1.simulateMotionDetected(true)
        var outC1: RunOutcome = RunOutcome.Aborted("event not captured")
        match (capC1.lastByName("motion_changed")) {
            case Some(e) =>
                let runC1 = TestUtils.runEvent(adapterC1, e, DEV, fxC1.policy, fxC1.memory)
                outC1 = runC1.ctx.outcome
                h.check(!TestUtils.traceHas(runC1.ctx, "set_light("), "C1: 未执行 set_light")
                h.check(TestUtils.memHasSource(fxC1.memory, "policy"), "C1: 已记录授权检查事件")
            case None => ()
        }
        h.check(TestUtils.isNoOp(outC1), "C1: 未授权 → NoOp（不执行）")
        h.check(outC1.detail().contains("未授权"), "C1: 原因包含「未授权」")
        let postC1 = adapterC1.getState(DEV)
        h.check(postC1.device.actuators.light.reported.power == Power.OFF, "C1: 灯保持 OFF（未动作）")
        println()

        // ---- 变体 C2：状态 STALE → 不执行 ----
        println("-------- 变体 C2：状态 STALE → 不执行 --------")
        let fxC2 = Fixture(DEV, true) // 已授权，但 get_state 返回 STALE
        let adapterC2 = fxC2.adapter
        adapterC2.simulateBrightness(false)
        let _ = adapterC2.setControlMode(DEV, ControlMode.REMOTE, "c2-mode")
        let _ = adapterC2.setLight(DEV, Power.OFF, "c2-off")
        let capC2 = TestEventCapture()
        adapterC2.subscribeEvents(DEV, { msg => capC2.record(msg) })
        adapterC2.simulateMotionDetected(true)
        let staleAdapter = StaleSnapshotAdapter(adapterC2)
        var outC2: RunOutcome = RunOutcome.Aborted("event not captured")
        match (capC2.lastByName("motion_changed")) {
            case Some(e) =>
                let runC2 = TestUtils.runEvent(staleAdapter, e, DEV, fxC2.policy, fxC2.memory)
                outC2 = runC2.ctx.outcome
                h.check(!TestUtils.traceHas(runC2.ctx, "set_light("), "C2: 未执行 set_light")
                h.check(TestUtils.memHasDetail(fxC2.memory, "STALE"), "C2: 记忆记录 STALE 拒绝")
            case None => ()
        }
        h.check(TestUtils.isNoOp(outC2), "C2: STALE → NoOp（不执行）")
        h.check(outC2.detail().contains("STALE"), "C2: 原因包含 STALE")
        let postC2 = adapterC2.getState(DEV)
        h.check(postC2.device.actuators.light.reported.power == Power.OFF, "C2: 灯保持 OFF（未动作）")
        h.check(postC2.device.control_mode == ControlMode.REMOTE, "C2: 模式保持 REMOTE")
        println()
        return h.summary("场景 C")
    }
}
