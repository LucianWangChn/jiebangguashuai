// test_main.cj —— 三种 Agent 最小场景自动化测试入口（agent.test 包）
//
// 运行方式：
//   powershell -ExecutionPolicy Bypass -File agent/build.ps1 -Tests
//   （build.ps1 第 9 步把 agent/tests 包构建为 build/bin/agent_tests.exe 并运行）
//
// 退出码 = 失败断言数（0 = 全部通过），与 src/main.cj 的自检约定一致。

package agent.test

main(): Int64 {
    var failures: Int64 = 0
    failures += ScenarioATests.run()
    failures += ScenarioBTests.run()
    failures += ScenarioCTests.run()
    failures += AutonomySupervisorTests.run()
    failures += RealAdapterTests.run()
    failures += ProductAgentServiceTests.run()
    println("----")
    if (failures == 0) {
        println("ALL AGENT TESTS PASSED (0 failures)")
        return 0
    }
    println(failures.toString() + " AGENT TEST CHECK(S) FAILED")
    return failures
}
