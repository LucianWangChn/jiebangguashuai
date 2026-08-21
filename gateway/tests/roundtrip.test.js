// roundtrip.test.js —— 模拟源最小闭环测试（GATEWAY_MINIMUM_ROUNDTRIP）
//
// 验证 DESIGN.md §2.1 / project.json next_gate：
//   Presence report -> Gateway decision -> light command -> state readback
//
// 覆盖：初始快照 / MODE_CONFLICT / REMOTE 执行+回读 / 幂等重放 /
//       延迟>5s→UNKNOWN 但命令已执行（回读确认）/ 离线 DEVICE_OFFLINE /
//       Gateway 本地决策（REMOTE 提议→授权→执行→回读；AUTO 不越权）。
//
// 证据边界：全部运行在模拟源，断言只到 E1/E2（软件层），不构成实体闭环（AGENTS.md 规则 2）。
// 本文件被 tests/run.js 加载（单进程 runner，见 harness.js）。

'use strict'

const { makeSuite, assert } = require('./harness')
const C = require('../internal/contract')
const { SimulatedDeviceSource } = require('../internal/simulated_source')
const { GatewayDecision } = require('../internal/decision')

const { tests, test } = makeSuite()

function cmd(command, args, requestId) {
  return C.commandFromJson({
    schema_version: '0.1-rc1', type: 'command', request_id: requestId,
    device_id: 'room_node_01', command, args
  })
}

function makeSource() {
  return new SimulatedDeviceSource({
    deviceId: 'room_node_01',
    onState: () => {},
    onEvent: () => {},
    onCommandResult: () => {}
  })
}

test('initial snapshot: AUTO / OFF / ONLINE', () => {
  const s = makeSource()
  const snap = s.getSnapshot()
  assert.equal(snap.device.control_mode, 'AUTO')
  assert.equal(snap.device.actuators.light.reported.power, 'OFF')
  assert.equal(snap.gateway.availability, 'ONLINE')
  s.stop()
})

test('AUTO mode set_light -> MODE_CONFLICT', async () => {
  const s = makeSource()
  const result = await s.sendCommand(cmd('set_light', { power: 'ON' }, 'r1'))
  assert.equal(result.status, 'FAILED')
  assert.equal(result.error.code, 'MODE_CONFLICT')
  s.stop()
})

test('REMOTE set_light(ON) -> SUCCESS + readback ON', async () => {
  const s = makeSource()
  await s.sendCommand(cmd('set_control_mode', { mode: 'REMOTE' }, 'm1'))
  const result = await s.sendCommand(cmd('set_light', { power: 'ON' }, 'l1'))
  assert.equal(result.status, 'SUCCESS')
  const snap = s.getSnapshot()
  assert.equal(snap.device.actuators.light.reported.power, 'ON')
  s.stop()
})

test('idempotent replay: same id same content; diff content conflict', async () => {
  const s = makeSource()
  await s.sendCommand(cmd('set_control_mode', { mode: 'REMOTE' }, 'm1'))
  const light = cmd('set_light', { power: 'ON' }, 'l1')
  const r1 = await s.sendCommand(light)
  const r2 = await s.sendCommand(light)
  assert.deepEqual(r2, r1)
  const r3 = await s.sendCommand(cmd('set_light', { power: 'OFF' }, 'l1'))
  assert.equal(r3.status, 'FAILED')
  assert.equal(r3.error.code, 'REQUEST_ID_CONFLICT')
  s.stop()
})

test('delay>5s -> UNKNOWN but command applied; readback confirms ON', async () => {
  const s = makeSource()
  await s.sendCommand(cmd('set_control_mode', { mode: 'REMOTE' }, 'm1'))
  s.simulateNetworkDelay(6000)
  const r = await s.sendCommand(cmd('set_light', { power: 'ON' }, 'l1'))
  assert.equal(r.status, 'UNKNOWN')
  assert.equal(r.error.code, 'RESULT_TIMEOUT')
  const snap = s.getSnapshot()
  assert.equal(snap.device.actuators.light.reported.power, 'ON') // 命令已执行，回读确认
  s.simulateNetworkDelay(0)
  s.stop()
})

test('offline -> DEVICE_OFFLINE', async () => {
  const s = makeSource()
  await s.sendCommand(cmd('set_control_mode', { mode: 'REMOTE' }, 'm1'))
  s.simulateOffline()
  const r = await s.sendCommand(cmd('set_light', { power: 'ON' }, 'l1'))
  assert.equal(r.status, 'FAILED')
  assert.equal(r.error.code, 'DEVICE_OFFLINE')
  s.simulateOnline()
  s.stop()
})

// ---------------------------------------------------------------------------
// Gateway 本地决策最小闭环（DESIGN.md §2.1：Gateway decision 兜底）
// ---------------------------------------------------------------------------

test('gateway decision: REMOTE motion proposes, confirm executes, readback ON', async () => {
  const s = makeSource()
  await s.sendCommand(cmd('set_control_mode', { mode: 'REMOTE' }, 'm1'))

  const authRequests = []
  const decision = new GatewayDecision({
    deviceId: 'room_node_01',
    sendCommand: (c) => s.sendCommand(c),
    notifyAutonomyRequest: (payload) => authRequests.push(payload),
    onState: () => {}
  })
  decision.updateState(s.getSnapshot())

  s.simulateBrightness(false)
  const before = s.getSnapshot()
  assert.equal(before.device.sensors.is_bright, false)
  s.simulateMotionDetected(true)
  const after = s.getSnapshot()
  assert.equal(after.device.sensors.motion_detected, true)
  assert.equal(after.device.actuators.light.reported.power, 'OFF') // REMOTE 下本地规则不动灯

  decision.updateState(after)
  const proposed = decision.onDeviceEvent({ name: 'motion_changed', data: { from: false, to: true } })
  assert.equal(proposed, 'proposed_ON')
  assert.equal(authRequests.length, 1)
  assert.equal(authRequests[0].kind, 'autonomy_request')
  const rid = authRequests[0].request_id

  const outcome = await decision.confirm(rid, true)
  assert.equal(outcome.ok, true)
  assert.equal(outcome.reason, 'executed')
  const finalSnap = s.getSnapshot()
  assert.equal(finalSnap.device.actuators.light.reported.power, 'ON') // 状态回读
  s.stop()
})

test('gateway decision: AUTO mode is not overridden (noop)', () => {
  const s = makeSource() // AUTO
  s.simulateBrightness(false)
  s.simulateMotionDetected(true) // AUTO 本地规则 → 灯 ON
  const snap = s.getSnapshot()
  assert.equal(snap.device.actuators.light.reported.power, 'ON')

  const authRequests = []
  const decision = new GatewayDecision({
    deviceId: 'room_node_01',
    sendCommand: () => Promise.reject(new Error('should not send')),
    notifyAutonomyRequest: (p) => authRequests.push(p),
    onState: () => {}
  })
  decision.updateState(snap)
  const result = decision.onDeviceEvent({ name: 'motion_changed', data: { from: false, to: true } })
  assert.equal(result, 'noop_auto_mode')
  assert.equal(authRequests.length, 0) // 不越权
  s.stop()
})

module.exports = { tests }
