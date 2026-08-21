// harness.js —— 单进程微型测试框架（避免 node --test 的 spawn 子进程，受 Windows 沙箱限制）
//
// 用法（tests/run.js）：
//   const { runAll } = require('./harness')
//   runAll([
//     ['contract', require('./contract.test').tests],
//     ['roundtrip', require('./roundtrip.test').tests],
//   ])
//
// 退出码 = 失败断言数（0 = 全部通过），与 agent 测试约定一致。

'use strict'

const assert = require('node:assert/strict')

function makeSuite() {
  const tests = []
  function test(name, fn) {
    tests.push({ name, fn })
  }
  return { tests, test }
}

/**
 * 顺序执行所有测试；输出 [PASS]/[FAIL]；返回失败数。
 * @param {Array<[string, Array<{name:string, fn:Function}>]>} suites
 */
async function runAll(suites) {
  let failures = 0
  for (const [label, tests] of suites) {
    for (const t of tests) {
      try {
        await t.fn()
        console.log(`[PASS] ${label}: ${t.name}`)
      } catch (e) {
        failures += 1
        console.log(`[FAIL] ${label}: ${t.name}`)
        console.log(`       ${e && e.message ? e.message : String(e)}`)
      }
    }
  }
  return failures
}

module.exports = { makeSuite, runAll, assert }
