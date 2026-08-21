// test_scenario_a.cj —— 场景 A：明确控制「开灯」自动化测试（agent.test 包）
//
// 对应 DEVICE_CONTRACT.md 第 18 节场景 A：
//   用户「开灯」→ get_state → 若 AUTO 则 set_control_mode(REMOTE) →
//   set_light(ON) → 等待 command_result → 回读确认 reported.power=ON。
//
// 前置（任务要求）：AUTO, light=OFF, motion=false, bright=true（即 Mock 初始状态）。
// 断言（任务要求）：gateway=ONLINE, 命令成功, reported.power=ON。
//
// 注意：reported.power=ON 与 CommandResult SUCCESS 只证明软件层输出已设置
// （E1），不代表实体灯已被独立确认（契约第 12 / 22 节）。

package agent.test

import agent.contract.*
import agent.adapter.*
import agent.planner.*

/// 场景 A 全部断言；返回失败数（0 = 通过）。
public class ScenarioATests {
    public static func run(): Int64 {
        let h = TestHarness()
        println("========== 场景 A：明确控制「开灯」 ==========")
        let DEV = "room_node_01"

        // ---- 前置：AUTO / light=OFF / motion=false / bright=true / ONLINE ----
        let fx = Fixture(DEV, true)
        let adapter = fx.adapter
        let pre = adapter.getState(DEV)
        h.check(pre.gateway.availability == Availability.ONLINE, "A: 前置 gateway=ONLINE")
        h.check(pre.device.control_mode == ControlMode.AUTO, "A: 前置 mode=AUTO")
        h.check(pre.device.actuators.light.reported.power == Power.OFF, "A: 前置 light=OFF")
        h.check(!pre.device.sensors.motion_detected, "A: 前置 motion=false")
        h.check(pre.device.sensors.is_bright, "A: 前置 bright=true")

        // ---- 步骤：输入「开灯」→ get_state → ensure_remote → set_light(ON) → 验证 ----
        let run = TestUtils.runGraph(adapter, InputClass.ExplicitCommand, "开灯", DEV, fx.policy, fx.memory)
        h.check(TestUtils.sameIds(TestUtils.stepIds(run.graph),
            ["get_state", "ensure_remote", "set_light", "verify_light"]),
            "A: 步骤链 get_state→ensure_remote→set_light→verify")
        h.check(TestUtils.isCompleted(run.ctx.outcome), "A: 结果 Completed")
        h.check(TestUtils.traceHas(run.ctx, "set_control_mode(REMOTE) -> SUCCESS"), "A: set_control_mode(REMOTE) 命令成功")
        h.check(TestUtils.traceHas(run.ctx, "set_light(ON) -> SUCCESS"), "A: set_light(ON) 命令成功")
        h.check(TestUtils.traceHas(run.ctx, "验证：reported.power=ON"), "A: 回读验证 reported.power=ON")
        h.check(run.ctx.request_id.size > 0, "A: set_light 使用幂等 request_id")

        // ---- 断言：gateway=ONLINE / mode=REMOTE / reported.power=ON ----
        let post = adapter.getState(DEV)
        h.check(post.gateway.availability == Availability.ONLINE, "A: 结果 gateway=ONLINE")
        h.check(post.device.control_mode == ControlMode.REMOTE, "A: 结果 mode=REMOTE")
        h.check(post.device.actuators.light.reported.power == Power.ON, "A: 结果 reported.power=ON")
        h.check(fx.memory.count() >= 4, "A: 语义事件已记录（get_state/模式/命令/验证）")

        println()
        return h.summary("场景 A")
    }
}
