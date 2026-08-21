// contract.test.js —— Device Contract 数据模型测试（对齐 agent 自检语义）
//
// 断言语义与 agent/src/main.cj SelfCheck 一致：
//   往返稳定、非法枚举拒绝、未知字段拒绝、schema_version 常量、seq>=0、from!=to。
// 本文件被 tests/run.js 加载（单进程 runner，见 harness.js）。

'use strict'

const { makeSuite, assert } = require('./harness')
const C = require('../internal/contract')

const { tests, test } = makeSuite()

const STATE_SAMPLE = {
  schema_version: '0.1-rc1', type: 'state', device_id: 'room_node_01',
  boot_id: 'boot-a1b2c3', seq: 128, uptime_ms: 382901,
  sensors: { motion_detected: true, is_bright: false },
  actuators: { light: { reported: { power: 'ON' } } },
  control_mode: 'AUTO'
}

const MOTION_EVENT = {
  schema_version: '0.1-rc1', type: 'event', device_id: 'room_node_01',
  boot_id: 'boot-a1b2c3', seq: 129, uptime_ms: 383210,
  name: 'motion_changed', data: { from: false, to: true }
}

const SET_LIGHT_CMD = {
  schema_version: '0.1-rc1', type: 'command', request_id: 'cmd-20260821-001',
  device_id: 'room_node_01', command: 'set_light', args: { power: 'ON' }
}

test('DeviceState round-trip', () => {
  const parsed = C.deviceStateFromJson(STATE_SAMPLE)
  assert.deepEqual(C.deviceStateToJson(parsed), STATE_SAMPLE)
  assert.equal(parsed.control_mode, 'AUTO')
  assert.equal(parsed.actuators.light.reported.power, 'ON')
})

test('DeviceEvent motion_changed round-trip', () => {
  const parsed = C.eventFromJson(MOTION_EVENT)
  assert.equal(parsed.name, 'motion_changed')
  assert.deepEqual(C.eventToJson(parsed.name, parsed, parsed.data, parsed.caused_by), MOTION_EVENT)
})

test('Command set_light round-trip', () => {
  const parsed = C.commandFromJson(SET_LIGHT_CMD)
  assert.equal(parsed.command, 'set_light')
  assert.deepEqual(C.commandToJson(parsed), SET_LIGHT_CMD)
})

test('strict: invalid Power rejected', () => {
  const bad = { ...SET_LIGHT_CMD, args: { power: 'MID' } }
  assert.throws(() => C.commandFromJson(bad), C.ContractError)
})

test('strict: unknown field rejected', () => {
  assert.throws(() => C.deviceStateFromJson({ ...STATE_SAMPLE, online: true }), C.ContractError)
})

test('strict: schema_version enforced', () => {
  assert.throws(() => C.deviceStateFromJson({ ...STATE_SAMPLE, schema_version: '0.2' }), C.ContractError)
})

test('strict: negative seq rejected', () => {
  assert.throws(() => C.deviceStateFromJson({ ...STATE_SAMPLE, seq: -1 }), C.ContractError)
})

test('strict: change from==to rejected (motion)', () => {
  const bad = { ...MOTION_EVENT, data: { from: true, to: true } }
  assert.throws(() => C.eventFromJson(bad), C.ContractError)
})

test('strict: change from==to rejected (power)', () => {
  const ev = {
    schema_version: '0.1-rc1', type: 'event', device_id: 'room_node_01',
    boot_id: 'boot-a1b2c3', seq: 131, uptime_ms: 384250,
    name: 'light_reported_changed', caused_by: { request_id: 'r1' },
    data: { from: 'ON', to: 'ON' }
  }
  assert.throws(() => C.eventFromJson(ev), C.ContractError)
})

test('snapshot round-trip with optional received_at omitted', () => {
  const snap = { device: STATE_SAMPLE, gateway: { availability: 'ONLINE', last_state_age_ms: 1200 } }
  const parsed = C.snapshotFromJson(snap)
  assert.deepEqual(C.snapshotToJson(parsed), snap)
})

test('ToolExecutionResult SUCCESS / FAILED / UNKNOWN round-trip', () => {
  const ok = { request_id: 'r1', status: 'SUCCESS', result: { reported: { light: { power: 'ON' } } } }
  assert.deepEqual(C.toolResultToJson(C.toolResultFromJson(ok)), ok)
  const failed = {
    request_id: 'r1', status: 'FAILED',
    error: { code: 'MODE_CONFLICT', message: 'set_light is not allowed while control_mode=AUTO' }
  }
  assert.deepEqual(C.toolResultToJson(C.toolResultFromJson(failed)), failed)
  const unknown = {
    request_id: 'r1', status: 'UNKNOWN',
    error: { code: 'RESULT_TIMEOUT', message: 'No command_result received within 5 seconds' }
  }
  assert.deepEqual(C.toolResultToJson(C.toolResultFromJson(unknown)), unknown)
})

test('strict: UNKNOWN error code must be RESULT_TIMEOUT', () => {
  assert.throws(() => C.toolResultFromJson({
    request_id: 'r1', status: 'UNKNOWN', error: { code: 'ACTUATOR_ERROR', message: 'x' }
  }), C.ContractError)
})

test('command with unicode device_id round-trip', () => {
  const cmd = { ...SET_LIGHT_CMD, device_id: '中文设备' }
  const parsed = C.commandFromJson(cmd)
  assert.equal(parsed.device_id, '中文设备')
  assert.deepEqual(C.commandToJson(parsed), cmd)
})

module.exports = { tests }
