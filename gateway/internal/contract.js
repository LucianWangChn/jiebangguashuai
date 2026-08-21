// contract.js —— Device Contract v0.1-rc1 数据模型（Gateway 侧）
//
// 与 agent/src/contract/* 语义严格一致（同一契约的两种实现）：
//   - 所有 fromJson 严格解析：非法枚举、未知字段（additionalProperties=false）、
//     schema_version/type 常量、seq>=0、change 事件 from!=to 均被拒绝；
//   - 序列化输出紧凑 JSON，字段顺序与契约样例一致；
//   - 本文件零依赖（纯 Node）。
//
// 契约来源：book/contracts/DEVICE_CONTRACT.md + device-contract.schema.json

'use strict'

const SCHEMA_VERSION = '0.1-rc1'

// ---------------------------------------------------------------------------
// 基础枚举（严格解析，非法值抛 ContractError）
// ---------------------------------------------------------------------------

class ContractError extends Error {
  constructor(msg) {
    super(msg)
    this.name = 'ContractError'
  }
}

const POWER = Object.freeze({ ON: 'ON', OFF: 'OFF' })
const CONTROL_MODE = Object.freeze({ AUTO: 'AUTO', REMOTE: 'REMOTE' })
const AVAILABILITY = Object.freeze({ ONLINE: 'ONLINE', STALE: 'STALE', OFFLINE: 'OFFLINE' })
const TOOL_STATUS = Object.freeze({ SUCCESS: 'SUCCESS', FAILED: 'FAILED', UNKNOWN: 'UNKNOWN' })

const DEVICE_ERROR_CODES = Object.freeze([
  'INVALID_ARGUMENT', 'UNKNOWN_DEVICE', 'MODE_CONFLICT',
  'ACTUATOR_ERROR', 'UNSUPPORTED_COMMAND', 'REQUEST_ID_CONFLICT'
])
const TOOL_ERROR_CODES = Object.freeze(['STALE_STATE', 'DEVICE_OFFLINE', 'ROUTING_ERROR'])

function parseEnum(name, value, allowed) {
  if (allowed.includes(value)) {
    return value
  }
  throw new ContractError(`field '${name}': invalid value '${value}' (allowed: ${allowed.join(', ')})`)
}

// ---------------------------------------------------------------------------
// 严格 JSON 校验辅助
// ---------------------------------------------------------------------------

function expectObject(v, ctx) {
  if (v === null || typeof v !== 'object' || Array.isArray(v)) {
    throw new ContractError(`${ctx}: expected JSON object`)
  }
  return v
}

function rejectUnknown(fields, allowed, ctx) {
  for (const k of Object.keys(fields)) {
    if (!allowed.includes(k)) {
      throw new ContractError(`${ctx}: unknown field '${k}' (additionalProperties=false)`)
    }
  }
}

function requireField(fields, key, ctx) {
  if (!(key in fields)) {
    throw new ContractError(`${ctx}: missing required field '${key}'`)
  }
  return fields[key]
}

function expectString(v, key) {
  if (typeof v !== 'string') {
    throw new ContractError(`field '${key}': expected string`)
  }
  return v
}

function expectBool(v, key) {
  if (typeof v !== 'boolean') {
    throw new ContractError(`field '${key}': expected boolean`)
  }
  return v
}

function expectNonNegInt(v, key) {
  if (!Number.isInteger(v) || v < 0) {
    throw new ContractError(`field '${key}': expected integer >= 0`)
  }
  return v
}

function expectConstString(fields, key, expected, ctx) {
  const s = expectString(requireField(fields, key, ctx), key)
  if (s !== expected) {
    throw new ContractError(`${ctx}: field '${key}' must be '${expected}', got '${s}'`)
  }
  return s
}

// ---------------------------------------------------------------------------
// DeviceState（契约 §4）
// ---------------------------------------------------------------------------

function sensorStateToJson(s) {
  return { motion_detected: s.motion_detected, is_bright: s.is_bright }
}

function sensorStateFromJson(v, ctx = 'SensorState') {
  const o = expectObject(v, ctx)
  rejectUnknown(o, ['motion_detected', 'is_bright'], ctx)
  return {
    motion_detected: expectBool(requireField(o, 'motion_detected', ctx), 'motion_detected'),
    is_bright: expectBool(requireField(o, 'is_bright', ctx), 'is_bright')
  }
}

function lightReportedToJson(r) {
  return { power: r.power }
}

function lightReportedFromJson(v, ctx = 'LightReportedState') {
  const o = expectObject(v, ctx)
  rejectUnknown(o, ['power'], ctx)
  return { power: parseEnum('power', expectString(requireField(o, 'power', ctx), 'power'), Object.values(POWER)) }
}

function actuatorStateToJson(a) {
  return { light: { reported: lightReportedToJson(a.light.reported) } }
}

function actuatorStateFromJson(v, ctx = 'ActuatorState') {
  const o = expectObject(v, ctx)
  rejectUnknown(o, ['light'], ctx)
  const light = expectObject(requireField(o, 'light', ctx), 'ActuatorState.light')
  rejectUnknown(light, ['reported'], 'ActuatorState.light')
  return { light: { reported: lightReportedFromJson(requireField(light, 'reported', ctx), 'LightState.reported') } }
}

function deviceStateToJson(s) {
  return {
    schema_version: SCHEMA_VERSION,
    type: 'state',
    device_id: s.device_id,
    boot_id: s.boot_id,
    seq: s.seq,
    uptime_ms: s.uptime_ms,
    sensors: sensorStateToJson(s.sensors),
    actuators: actuatorStateToJson(s.actuators),
    control_mode: s.control_mode
  }
}

function deviceStateFromJson(v) {
  const o = expectObject(v, 'DeviceState')
  rejectUnknown(o,
    ['schema_version', 'type', 'device_id', 'boot_id', 'seq', 'uptime_ms', 'sensors', 'actuators', 'control_mode'],
    'DeviceState')
  expectConstString(o, 'schema_version', SCHEMA_VERSION, 'DeviceState')
  expectConstString(o, 'type', 'state', 'DeviceState')
  return {
    device_id: expectString(requireField(o, 'device_id', 'DeviceState'), 'device_id'),
    boot_id: expectString(requireField(o, 'boot_id', 'DeviceState'), 'boot_id'),
    seq: expectNonNegInt(requireField(o, 'seq', 'DeviceState'), 'seq'),
    uptime_ms: expectNonNegInt(requireField(o, 'uptime_ms', 'DeviceState'), 'uptime_ms'),
    sensors: sensorStateFromJson(requireField(o, 'sensors', 'DeviceState')),
    actuators: actuatorStateFromJson(requireField(o, 'actuators', 'DeviceState')),
    control_mode: parseEnum('control_mode',
      expectString(requireField(o, 'control_mode', 'DeviceState'), 'control_mode'), Object.values(CONTROL_MODE))
  }
}

// ---------------------------------------------------------------------------
// DeviceSnapshot（契约 §15.1）
// ---------------------------------------------------------------------------

function gatewayStateToJson(g) {
  const out = { availability: g.availability, last_state_age_ms: g.last_state_age_ms }
  if (g.received_at !== undefined && g.received_at !== null) {
    out.received_at = g.received_at
  }
  return out
}

function gatewayStateFromJson(v) {
  const o = expectObject(v, 'GatewayState')
  rejectUnknown(o, ['availability', 'last_state_age_ms', 'received_at'], 'GatewayState')
  const g = {
    availability: parseEnum('availability',
      expectString(requireField(o, 'availability', 'GatewayState'), 'availability'), Object.values(AVAILABILITY)),
    last_state_age_ms: expectNonNegInt(requireField(o, 'last_state_age_ms', 'GatewayState'), 'last_state_age_ms')
  }
  if ('received_at' in o) {
    g.received_at = expectString(o.received_at, 'received_at')
  }
  return g
}

function snapshotToJson(s) {
  return { device: deviceStateToJson(s.device), gateway: gatewayStateToJson(s.gateway) }
}

function snapshotFromJson(v) {
  const o = expectObject(v, 'DeviceSnapshot')
  rejectUnknown(o, ['device', 'gateway'], 'DeviceSnapshot')
  return {
    device: deviceStateFromJson(requireField(o, 'device', 'DeviceSnapshot')),
    gateway: gatewayStateFromJson(requireField(o, 'gateway', 'DeviceSnapshot'))
  }
}

// ---------------------------------------------------------------------------
// DeviceEvent（契约 §7）
// ---------------------------------------------------------------------------

const EVENT_NAMES = ['motion_changed', 'brightness_changed', 'light_reported_changed', 'control_mode_changed']

function causedByToJson(cb) {
  if (cb && cb.request_id !== undefined && cb.request_id !== null) {
    return { request_id: cb.request_id }
  }
  return { source: 'LOCAL_AUTO' }
}

function causedByFromJson(v) {
  const o = expectObject(v, 'CausedBy')
  if ('request_id' in o) {
    rejectUnknown(o, ['request_id'], 'CausedBy')
    return { request_id: expectString(o.request_id, 'request_id') }
  }
  rejectUnknown(o, ['source'], 'CausedBy')
  const src = expectString(requireField(o, 'source', 'CausedBy'), 'source')
  if (src !== 'LOCAL_AUTO') {
    throw new ContractError(`CausedBy: invalid source '${src}' (only LOCAL_AUTO)`)
  }
  return { source: 'LOCAL_AUTO' }
}

function eventHeaderFromJson(o, name, ctx) {
  rejectUnknown(o,
    ['schema_version', 'type', 'device_id', 'boot_id', 'seq', 'uptime_ms', 'name', 'data', 'caused_by'],
    ctx)
  expectConstString(o, 'schema_version', SCHEMA_VERSION, ctx)
  expectConstString(o, 'type', 'event', ctx)
  expectConstString(o, 'name', name, ctx)
  return {
    device_id: expectString(requireField(o, 'device_id', ctx), 'device_id'),
    boot_id: expectString(requireField(o, 'boot_id', ctx), 'boot_id'),
    seq: expectNonNegInt(requireField(o, 'seq', ctx), 'seq'),
    uptime_ms: expectNonNegInt(requireField(o, 'uptime_ms', ctx), 'uptime_ms')
  }
}

function boolChangeFromJson(v) {
  const o = expectObject(v, 'BoolChange')
  rejectUnknown(o, ['from', 'to'], 'BoolChange')
  const from = expectBool(requireField(o, 'from', 'BoolChange'), 'from')
  const to = expectBool(requireField(o, 'to', 'BoolChange'), 'to')
  if (from === to) {
    throw new ContractError('BoolChange: from and to must differ (schema oneOf)')
  }
  return { from, to }
}

function powerChangeFromJson(v) {
  const o = expectObject(v, 'PowerChange')
  rejectUnknown(o, ['from', 'to'], 'PowerChange')
  const from = parseEnum('from', expectString(requireField(o, 'from', 'PowerChange'), 'from'), Object.values(POWER))
  const to = parseEnum('to', expectString(requireField(o, 'to', 'PowerChange'), 'to'), Object.values(POWER))
  if (from === to) {
    throw new ContractError('PowerChange: from and to must differ (schema oneOf)')
  }
  return { from, to }
}

function controlModeChangeFromJson(v) {
  const o = expectObject(v, 'ControlModeChange')
  rejectUnknown(o, ['from', 'to'], 'ControlModeChange')
  const from = parseEnum('from', expectString(requireField(o, 'from', 'ControlModeChange'), 'from'), Object.values(CONTROL_MODE))
  const to = parseEnum('to', expectString(requireField(o, 'to', 'ControlModeChange'), 'to'), Object.values(CONTROL_MODE))
  if (from === to) {
    throw new ContractError('ControlModeChange: from and to must differ (schema oneOf)')
  }
  return { from, to }
}

/** 事件通用序列化（data 与可选 caused_by 由调用方给出） */
function eventToJson(name, header, data, causedBy) {
  const out = {
    schema_version: SCHEMA_VERSION,
    type: 'event',
    device_id: header.device_id,
    boot_id: header.boot_id,
    seq: header.seq,
    uptime_ms: header.uptime_ms,
    name,
    data
  }
  if (causedBy !== undefined && causedBy !== null) {
    out.caused_by = causedByToJson(causedBy)
  }
  return out
}

function eventFromJson(v) {
  const o = expectObject(v, 'DeviceEvent')
  const name = expectString(requireField(o, 'name', 'DeviceEvent'), 'name')
  if (!EVENT_NAMES.includes(name)) {
    throw new ContractError(`DeviceEvent: unknown event name '${name}'`)
  }
  const header = eventHeaderFromJson(o, name, `DeviceEvent(${name})`)
  let causedBy = null
  if ('caused_by' in o) {
    causedBy = causedByFromJson(o.caused_by)
  }
  let data
  if (name === 'motion_changed' || name === 'brightness_changed') {
    data = boolChangeFromJson(o.data)
  } else if (name === 'light_reported_changed') {
    data = powerChangeFromJson(o.data)
  } else {
    data = controlModeChangeFromJson(o.data)
  }
  return { ...header, name, data, caused_by: causedBy }
}

// ---------------------------------------------------------------------------
// Command（契约 §9/§10/§11）
// ---------------------------------------------------------------------------

function commandToJson(cmd) {
  const base = {
    schema_version: SCHEMA_VERSION,
    type: 'command',
    request_id: cmd.request_id,
    device_id: cmd.device_id
  }
  if (cmd.command === 'set_light') {
    return { ...base, command: 'set_light', args: { power: cmd.args.power } }
  }
  if (cmd.command === 'set_control_mode') {
    return { ...base, command: 'set_control_mode', args: { mode: cmd.args.mode } }
  }
  throw new ContractError(`Command: unknown command '${cmd.command}'`)
}

function commandFromJson(v) {
  const o = expectObject(v, 'Command')
  rejectUnknown(o, ['schema_version', 'type', 'request_id', 'device_id', 'command', 'args'], 'Command')
  expectConstString(o, 'schema_version', SCHEMA_VERSION, 'Command')
  expectConstString(o, 'type', 'command', 'Command')
  const command = expectString(requireField(o, 'command', 'Command'), 'command')
  const args = expectObject(requireField(o, 'args', 'Command'), 'Command.args')
  const base = {
    request_id: expectString(requireField(o, 'request_id', 'Command'), 'request_id'),
    device_id: expectString(requireField(o, 'device_id', 'Command'), 'device_id')
  }
  if (command === 'set_light') {
    rejectUnknown(args, ['power'], 'Command.args')
    return { ...base, command: 'set_light',
      args: { power: parseEnum('power', expectString(requireField(args, 'power', 'Command.args'), 'power'), Object.values(POWER)) } }
  }
  if (command === 'set_control_mode') {
    rejectUnknown(args, ['mode'], 'Command.args')
    return { ...base, command: 'set_control_mode',
      args: { mode: parseEnum('mode', expectString(requireField(args, 'mode', 'Command.args'), 'mode'), Object.values(CONTROL_MODE)) } }
  }
  throw new ContractError(`Command: unknown command '${command}'`)
}

// ---------------------------------------------------------------------------
// ToolExecutionResult（契约 §16）
// ---------------------------------------------------------------------------

function deviceErrorToJson(e) {
  return { code: e.code, message: e.message }
}

function toolErrorToJson(e) {
  return { code: e.code, message: e.message }
}

function toolResultToJson(r) {
  const base = { request_id: r.request_id, status: r.status }
  if (r.status === TOOL_STATUS.SUCCESS) {
    // 契约 §16：result = { reported: { light? / control_mode? } }（minProperties=1）
    // 内部表示扁平（result.light / result.control_mode），JSON 打包为 reported
    const reported = {}
    if (r.result && r.result.light !== undefined && r.result.light !== null) {
      reported.light = lightReportedToJson(r.result.light)
    }
    if (r.result && r.result.control_mode !== undefined && r.result.control_mode !== null) {
      reported.control_mode = r.result.control_mode
    }
    if (Object.keys(reported).length === 0) {
      throw new ContractError('ToolExecutionResult: at least one of light / control_mode is required')
    }
    return { ...base, result: { reported } }
  }
  return { ...base, error: r.error }
}

function toolResultFromJson(v) {
  const o = expectObject(v, 'ToolExecutionResult')
  rejectUnknown(o, ['request_id', 'status', 'result', 'error'], 'ToolExecutionResult')
  const status = parseEnum('status', expectString(requireField(o, 'status', 'ToolExecutionResult'), 'status'),
    Object.values(TOOL_STATUS))
  const request_id = expectString(requireField(o, 'request_id', 'ToolExecutionResult'), 'request_id')
  if (status === TOOL_STATUS.SUCCESS) {
    const payload = expectObject(requireField(o, 'result', 'ToolExecutionResult'), 'result')
    rejectUnknown(payload, ['reported'], 'ToolExecutionResult.result')
    const reported = expectObject(requireField(payload, 'reported', 'ToolExecutionResult.result'), 'reported')
    rejectUnknown(reported, ['light', 'control_mode'], 'ToolExecutionResult.result.reported')
    const result = {}
    if ('light' in reported) {
      result.light = lightReportedFromJson(reported.light)
    }
    if ('control_mode' in reported) {
      result.control_mode = parseEnum('control_mode', expectString(reported.control_mode, 'control_mode'),
        Object.values(CONTROL_MODE))
    }
    if (!('light' in result) && !('control_mode' in result)) {
      throw new ContractError('ToolExecutionResult: at least one of light / control_mode is required')
    }
    return { request_id, status, result }
  }
  const errObj = expectObject(requireField(o, 'error', 'ToolExecutionResult'), 'error')
  rejectUnknown(errObj, ['code', 'message'], 'ToolExecutionResult.error')
  const code = expectString(requireField(errObj, 'code', 'ToolExecutionResult.error'), 'code')
  const message = expectString(requireField(errObj, 'message', 'ToolExecutionResult.error'), 'message')
  if (status === TOOL_STATUS.FAILED) {
    if (DEVICE_ERROR_CODES.includes(code) || TOOL_ERROR_CODES.includes(code)) {
      return { request_id, status, error: { code, message } }
    }
    throw new ContractError(`ToolExecutionResult: invalid error code '${code}'`)
  }
  // UNKNOWN：code 必须为 RESULT_TIMEOUT
  if (code !== 'RESULT_TIMEOUT') {
    throw new ContractError(`ToolExecutionResult: UNKNOWN error code must be RESULT_TIMEOUT, got '${code}'`)
  }
  return { request_id, status, error: { code, message } }
}

// ---------------------------------------------------------------------------
// 导出
// ---------------------------------------------------------------------------

module.exports = {
  SCHEMA_VERSION,
  POWER,
  CONTROL_MODE,
  AVAILABILITY,
  TOOL_STATUS,
  EVENT_NAMES,
  DEVICE_ERROR_CODES,
  TOOL_ERROR_CODES,
  ContractError,
  deviceStateToJson,
  deviceStateFromJson,
  gatewayStateToJson,
  gatewayStateFromJson,
  snapshotToJson,
  snapshotFromJson,
  eventToJson,
  eventFromJson,
  commandToJson,
  commandFromJson,
  toolResultToJson,
  toolResultFromJson,
  causedByToJson,
  causedByFromJson
}
