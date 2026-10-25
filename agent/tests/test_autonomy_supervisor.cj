// test_autonomy_supervisor.cj —— 常驻自治监督器状态机与事件执行测试。

package agent.test

import agent.contract.*
import agent.runtime.*
import std.time.*

public class AutonomySupervisorTests {
    public static func run(): Int64 {
        let h = TestHarness()
        println("========== AutonomySupervisor 常驻自治 ==========")
        let dev = "room_node_01"

        // 主路径：REMOTE + 暗 + motion false->true，经正式 AgentRuntime 开灯。
        let fx = Fixture(dev, false)
        fx.adapter.simulateBrightness(false)
        let _ = fx.adapter.setControlMode(dev, ControlMode.REMOTE, "sup-mode")
        let _ = fx.adapter.setLight(dev, Power.OFF, "sup-off")
        let supervisor = AutonomySupervisor(fx.adapter, dev, enabled: true, heartbeatPeriodMs: 200)
        supervisor.start()
        sleep(Duration.millisecond * 20)
        var status = supervisor.status()
        h.check(status.running, "Supervisor: 后台已启动")
        h.check(status.enabled, "Supervisor: 自治策略已启用")
        h.check(status.subscription_active, "Supervisor: 事件订阅已建立")
        h.check(status.autonomy == "ENABLED", "Supervisor: ONLINE+订阅后自治 ENABLED")

        fx.adapter.simulateMotionDetected(true)
        sleep(Duration.millisecond * 20)
        let post = fx.adapter.getState(dev)
        status = supervisor.status()
        h.check(post.device.actuators.light.reported.power == Power.ON,
            "Supervisor: motion false->true + 暗 -> AgentRuntime 真正执行开灯")
        h.check(status.event_count >= 1, "Supervisor: 记录设备事件")
        h.check(status.run_count >= 1, "Supervisor: 事件触发 Planner 运行")
        h.check(status.last_event == "motion_changed", "Supervisor: last_event=motion_changed")

        // OFFLINE 必须立即挂起；恢复 ONLINE 后必须重新同步才能 ENABLED。
        let beforeResync = status.resync_count
        fx.adapter.simulateOffline()
        status = supervisor.refreshNow()
        h.check(status.availability == "OFFLINE", "Supervisor: OFFLINE 可见")
        h.check(status.autonomy == "SUSPENDED", "Supervisor: OFFLINE -> SUSPENDED")

        fx.adapter.simulateOnline()
        status = supervisor.refreshNow()
        h.check(status.availability == "ONLINE", "Supervisor: 恢复 ONLINE")
        h.check(status.autonomy == "ENABLED", "Supervisor: fresh snapshot 后恢复 ENABLED")
        h.check(status.resync_count > beforeResync, "Supervisor: 恢复前完成 resync")

        // 动态关闭自治后，即使事件到达也不能执行新的 Agent 动作。
        let beforeRuns = status.run_count
        status = supervisor.setEnabled(false)
        h.check(status.autonomy == "SUSPENDED", "Supervisor: 动态禁用 -> SUSPENDED")
        fx.adapter.simulateMotionDetected(false)
        fx.adapter.simulateMotionDetected(true)
        sleep(Duration.millisecond * 20)
        status = supervisor.status()
        h.check(status.run_count == beforeRuns, "Supervisor: 禁用后事件不触发 Planner")
        supervisor.stop()
        status = supervisor.status()
        h.check(!status.running && status.autonomy == "SUSPENDED", "Supervisor: stop 幂等安全")

        println()
        return h.summary("AutonomySupervisor")
    }
}