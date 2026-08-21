// run.js —— Gateway 测试入口（单进程 runner，避免 node --test 的 spawn 子进程）
//
// 用法：
//   node gateway/tests/run.js
// 退出码 = 失败断言数（0 = 全部通过）。

'use strict'

const { runAll } = require('./harness')

async function main() {
  const contract = require('./contract.test')
  const roundtrip = require('./roundtrip.test')
  const failures = await runAll([
    ['contract', contract.tests],
    ['roundtrip', roundtrip.tests]
  ])
  console.log('----')
  if (failures === 0) {
    console.log('ALL GATEWAY TESTS PASSED (0 failures)')
  } else {
    console.log(`${failures} GATEWAY TEST(S) FAILED`)
  }
  process.exit(failures === 0 ? 0 : failures)
}

main().catch((e) => {
  console.error('test runner fatal:', e)
  process.exit(99)
})
