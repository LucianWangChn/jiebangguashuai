// test_scenario_b.cj —— 场景 B：模糊需求「屋里有点暗」自动化测试（agent.test 包）
//
// 对应 DEVICE_CONTRACT.md 第 18 节场景 B：
//   get_state → 必须确认状态 FRESH/ONLINE → 读 is_bright → 根据策略决定是否
//   切 REMOTE 并开灯 → 执行后检查结果；状态 STALE 时不得用旧 is_bright 做自动控制。
//
// 主路径前置（任务要求）：AUTO, is_bright=false, motion=true。
// 变体 B1：is_bright=true 但用户说暗 → 澄清，不执行。
// 变体 B2：状态 STALE → 返回「状态陈旧」，不自治。

package agent.test

import agent.contract.*
import agent.adapter.*
import agent.planner.*

/// 场景 B 全部断言（主路径 + 变体 B1/B2）；返回失败数（0 = 通过）。
public class ScenarioBTests {
    public static func run(): Int64 {
        let h = TestHarness()
        println("========== 场景 B：模糊需求「屋里有点暗」 ==========")
        let DEV = "room_node_01"

        // ---- 主路径：AUTO / is_bright=false / motion=true ----
        let fx = Fixture(DEV, true)
        let adapter = fx.adapter
        adapter.simulateBrightness(false) // is_bright=false（AUTO：motion=false → 灯 OFF）
        adapter.simulateMotionDetected(true) // motion=true（AUTO 本地规则 → 灯 ON）
        let pre = adapter.getState(DEV)
        h.check(pre.gateway.availability == Availability.ONLINE, "B: 前置 gateway=ONLINE")
        h.check(pre.device.control_mode == ControlMode.AUTO, "B: 前置 mode=AUTO")
        h.check(!pre.device.sensors.is_bright, "B: 前置 is_bright=false")
        h.check(pre.device.sensors.motion_detected, "B: 前置 motion=true")

        // 输入「屋里有点暗」→ get_state（FRESH）→ 决策（is_bright=false → ON）→ 执行
        let run = TestUtils.runGraph(adapter, InputClass.FuzzyRequest, "屋里有点暗", DEV, fx.policy, fx.memory)
        h.check(TestUtils.isCompleted(run.ctx.outcome), "B: 暗 → Completed")
        h.check(TestUtils.traceHas(run.ctx, "决策：is_bright=false → 开灯"), "B: 决策依据 is_bright=false")
        h.check(TestUtils.traceHas(run.ctx, "set_control_mode(REMOTE) -> SUCCESS"), "B: 先切 REMOTE")
        h.check(TestUtils.traceHas(run.ctx, "set_light(ON) -> SUCCESS"), "B: set_light(ON) 命令成功")
        let post = adapter.getState(DEV)
        h.check(post.gateway.availability == Availability.ONLINE, "B: 结果 gateway=ONLINE")
        h.check(post.device.control_mode == ControlMode.REMOTE, "B: 结果 mode=REMOTE")
        h.check(post.device.actuators.light.reported.power == Power.ON, "B: 结果 reported.power=ON")
        println()

        // ---- 变体 B1：is_bright=true 但用户说暗 → 澄清，不执行 ----
        println("-------- 变体 B1：环境亮却说暗 → 澄清不执行 --------")
        let fxB1 = Fixture(DEV, true) // 初始 bright=true / light=OFF / AUTO
        let preB1 = fxB1.adapter.getState(DEV)
        h.check(preB1.device.sensors.is_bright, "B1: 前置 is_bright=true")
        let runB1 = TestUtils.runGraph(fxB1.adapter, InputClass.FuzzyRequest, "屋里有点暗", DEV, fxB1.policy, fxB1.memory)
        h.check(TestUtils.isClarified(runB1.ctx.outcome), "B1: 亮 → Clarified（澄清）")
        h.check(runB1.ctx.outcome.detail().contains("亮"), "B1: 澄清说明环境是亮的")
        h.check(TestUtils.traceHas(runB1.ctx, "决策：is_bright=true → 澄清"), "B1: 决策依据 is_bright=true")
        h.check(!TestUtils.traceHas(runB1.ctx, "set_light("), "B1: 未执行 set_light")
        let postB1 = fxB1.adapter.getState(DEV)
        h.check(postB1.device.actuators.light.reported.power == Power.OFF, "B1: 灯保持 OFF（不动作）")
        h.check(postB1.device.control_mode == ControlMode.AUTO, "B1: 模式保持 AUTO")
        println()

        // ---- 变体 B2：状态 STALE → 返回「状态陈旧」，不自治 ----
        println("-------- 变体 B2：状态 STALE → 返回「状态陈旧」不执行 --------")
        let fxB2 = Fixture(DEV, true)
        fxB2.adapter.simulateBrightness(false)
        fxB2.adapter.simulateMotionDetected(true)
        let staleAdapter = StaleSnapshotAdapter(fxB2.adapter) // get_state 返回 STALE
        let runB2 = TestUtils.runGraph(staleAdapter, InputClass.FuzzyRequest, "屋里有点暗", DEV, fxB2.policy, fxB2.memory)
        h.check(TestUtils.isEscalated(runB2.ctx.outcome), "B2: STALE → Escalated（不自治）")
        h.check(runB2.ctx.outcome.detail().contains("STALE"), "B2: 返回「状态 STALE」")
        h.check(TestUtils.memHasDetail(fxB2.memory, "STALE"), "B2: 记忆记录 STALE 拒绝")
        h.check(!TestUtils.traceHas(runB2.ctx, "set_light("), "B2: 未执行 set_light")
        h.check(!TestUtils.traceHas(runB2.ctx, "set_control_mode("), "B2: 未执行 set_control_mode")
        let postB2 = fxB2.adapter.getState(DEV)
        h.check(postB2.device.control_mode == ControlMode.AUTO, "B2: 模式保持 AUTO")
        h.check(postB2.device.actuators.light.reported.power == Power.ON,
            "B2: 灯保持本地规则结果 ON（Agent 未干预）")
        println()
        return h.summary("场景 B")
    }
}
