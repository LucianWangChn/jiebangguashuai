// simulated_source.js —— 模拟 WS63 设备数据源（DeviceSource 实现）
//
// 行为对齐 agent/src/adapter/mock_adapter.cj 与契约 §17：
//   - 初始 AUTO / OFF / ONLINE；
//   - AUTO 规则：motion_detected && !is_bright → light=ON，否则 OFF；
//   - AUTO 下 set_light → FAILED / MODE_CONFLICT；REMOTE 下直接执行；
//   - 模式切换：AUTO→REMOTE 保留 power；REMOTE→AUTO 立即按传感器重算；
//   - request_id 幂等：同 id 同内容返回原结果；同 id 不同内容 REQUEST_ID_CONFLICT；
//   - 可配置网络延迟；>5s 时命令结果按 Tool 侧超时返回 UNKNOWN（命令本身已执行）；
//   - 状态变化立即推送 + 每 5s 心跳（DeviceState）；
//   - 变化同时产生规范化 DeviceEvent。
//
// 内部表示约定：sendCommand 返回**扁平内部结果**
//   { request_id, status, result: { light?: {power}, control_mode?: 'AUTO'|'REMOTE' } } 或
//   { request_id, status, error: { code, message } }
// 由出口层（http_server）负责用 contract.toolResultToJson 序列化为契约 JSON（result.reported 包装）。
//
// 证据边界：这是模拟源，任何 PASS 只到 E1（软件层），不得冒充实体闭环（AGENTS.md 规则 2）。

'use strict'

const C = require('./contract')

const AUTO_PERIOD_MS = 500
const HEARTBEAT_PERIOD_MS = 5000
const COMMAND_RESULT_TIMEOUT_MS = 5000
const STALE_AFTER_MS = 15000

class SimulatedDeviceSource {
  /**
   * @param {object} opts { deviceId, onState, onEvent, onCommandResult, now? }
   *        onState(state) / onEvent(event) 由 Gateway 注入（南向推送）。
   */
  constructor(opts) {
    this.deviceId = opts.deviceId || 'room_node_01'
    this.onState = opts.onState || (() => {})
    this.onEvent = opts.onEvent || (() => {})
    this.onCommandResult = opts.onCommandResult || (() => {})
    this.now = opts.now || (() => Date.now())

    this.motion = false
    this.bright = true
    this.power = C.POWER.OFF
    this.mode = C.CONTROL_MODE.AUTO
    this.online = true
    this.networkDelayMs = 0

    this.bootCount = 0
    this.seq = 0
    this.bootAt = this.now()
    this.lastStateAt = this.now()
    this.ledger = new Map() // request_id -> { fingerprint, result }

    this.timers = []
  }

  // ------------------------------------------------------------------
  // DeviceSource 生命周期
  // ------------------------------------------------------------------

  start() {
    this.timers.push(setInterval(() => this.autoLoopRun(), AUTO_PERIOD_MS))
    this.timers.push(setInterval(() => this.heartbeatRun(), HEARTBEAT_PERIOD_MS))
  }

  stop() {
    for (const t of this.timers) {
      clearInterval(t)
    }
    this.timers = []
  }

  // ------------------------------------------------------------------
  // 状态查询（同步快照，供 HTTP /snapshot 直接使用）
  // ------------------------------------------------------------------

  getSnapshot() {
    return {
      device: this.buildState(this.seq),
      gateway: this.buildGateway()
    }
  }

  // ------------------------------------------------------------------
  // 命令执行（DeviceSource 接口：sendCommand）
  // ------------------------------------------------------------------

  /**
   * @param {object} cmd 已解析的 Command（契约 §9）
   * @returns {Promise<object>} 扁平内部 ToolExecutionResult
   */
  async sendCommand(cmd) {
    if (cmd.command === 'set_light') {
      return this.doSetLight(cmd)
    }
    if (cmd.command === 'set_control_mode') {
      return this.doSetControlMode(cmd)
    }
    return {
      request_id: cmd.request_id,
      status: C.TOOL_STATUS.FAILED,
      error: { code: 'UNSUPPORTED_COMMAND', message: `unsupported command '${cmd.command}'` }
    }
  }

  async doSetLight(cmd) {
    const power = cmd.args.power
    const requestId = cmd.request_id
    const fp = `set_light:power=${power}`
    if (this.ledger.has(requestId)) {
      const entry = this.ledger.get(requestId)
      if (entry.fingerprint === fp) {
        return entry.result // 幂等重放（内部扁平表示）
      }
      return {
        request_id: requestId, status: C.TOOL_STATUS.FAILED,
        error: { code: 'REQUEST_ID_CONFLICT', message: `request_id '${requestId}' was already used with different command content` }
      }
    }
    if (!this.online) {
      return {
        request_id: requestId, status: C.TOOL_STATUS.FAILED,
        error: { code: 'DEVICE_OFFLINE', message: `device '${this.deviceId}' is offline` }
      }
    }

    let result
    const outbound = []
    if (this.mode === C.CONTROL_MODE.AUTO) {
      result = {
        request_id: requestId, status: C.TOOL_STATUS.FAILED,
        error: { code: 'MODE_CONFLICT', message: 'set_light is not allowed while control_mode=AUTO' }
      }
    } else {
      if (power !== this.power) {
        const from = this.power
        this.power = power
        outbound.push(this.event('light_reported_changed', { from, to: power }, { request_id: requestId }))
        outbound.push(this.state())
      }
      result = {
        request_id: requestId, status: C.TOOL_STATUS.SUCCESS,
        result: { light: { power } }
      }
    }

    // 网络延迟 > 5s → 结果按 Tool 侧超时返回 UNKNOWN（命令本身已执行）
    if (this.networkDelayMs > COMMAND_RESULT_TIMEOUT_MS) {
      const delivered = {
        request_id: requestId, status: C.TOOL_STATUS.UNKNOWN,
        error: { code: 'RESULT_TIMEOUT', message: 'No command_result received within 5 seconds' }
      }
      this.ledger.set(requestId, { fingerprint: fp, result: delivered })
      this.deliver(outbound)
      return delivered
    }

    this.ledger.set(requestId, { fingerprint: fp, result })
    this.deliver(outbound)
    if (this.networkDelayMs > 0) {
      await sleep(this.networkDelayMs)
    }
    return result
  }

  async doSetControlMode(cmd) {
    const mode = cmd.args.mode
    const requestId = cmd.request_id
    const fp = `set_control_mode:mode=${mode}`
    if (this.ledger.has(requestId)) {
      const entry = this.ledger.get(requestId)
      if (entry.fingerprint === fp) {
        return entry.result
      }
      return {
        request_id: requestId, status: C.TOOL_STATUS.FAILED,
        error: { code: 'REQUEST_ID_CONFLICT', message: `request_id '${requestId}' was already used with different command content` }
      }
    }
    if (!this.online) {
      return {
        request_id: requestId, status: C.TOOL_STATUS.FAILED,
        error: { code: 'DEVICE_OFFLINE', message: `device '${this.deviceId}' is offline` }
      }
    }

    let result
    const outbound = []
    if (mode === this.mode) {
      result = { request_id: requestId, status: C.TOOL_STATUS.SUCCESS, result: { control_mode: mode } }
    } else {
      const from = this.mode
      this.mode = mode
      outbound.push(this.event('control_mode_changed', { from, to: mode }, { request_id: requestId }))
      if (mode === C.CONTROL_MODE.AUTO) {
        this.applyAutoRule(outbound) // REMOTE→AUTO：立即按传感器重算
      }
      outbound.push(this.state())
      result = { request_id: requestId, status: C.TOOL_STATUS.SUCCESS, result: { control_mode: mode } }
    }

    if (this.networkDelayMs > COMMAND_RESULT_TIMEOUT_MS) {
      const delivered = {
        request_id: requestId, status: C.TOOL_STATUS.UNKNOWN,
        error: { code: 'RESULT_TIMEOUT', message: 'No command_result received within 5 seconds' }
      }
      this.ledger.set(requestId, { fingerprint: fp, result: delivered })
      this.deliver(outbound)
      return delivered
    }

    this.ledger.set(requestId, { fingerprint: fp, result })
    this.deliver(outbound)
    if (this.networkDelayMs > 0) {
      await sleep(this.networkDelayMs)
    }
    return result
  }

  // ------------------------------------------------------------------
  // 测试辅助（模拟物理世界 / 链路）
  // ------------------------------------------------------------------

  simulateMotionDetected(v) {
    if (v === this.motion) {
      return
    }
    const from = this.motion
    this.motion = v
    const outbound = [this.event('motion_changed', { from, to: v })]
    if (this.mode === C.CONTROL_MODE.AUTO) {
      this.applyAutoRule(outbound)
    }
    outbound.push(this.state())
    this.deliver(outbound)
  }

  simulateBrightness(v) {
    if (v === this.bright) {
      return
    }
    const from = this.bright
    this.bright = v
    const outbound = [this.event('brightness_changed', { from, to: v })]
    if (this.mode === C.CONTROL_MODE.AUTO) {
      this.applyAutoRule(outbound)
    }
    outbound.push(this.state())
    this.deliver(outbound)
  }

  simulateOffline() {
    this.online = false
  }

  simulateOnline() {
    this.online = true
    this.deliver([this.state()])
  }

  simulateNetworkDelay(ms) {
    this.networkDelayMs = ms < 0 ? 0 : ms
  }

  // ------------------------------------------------------------------
  // 后台固件循环
  // ------------------------------------------------------------------

  autoLoopRun() {
    const outbound = []
    if (this.mode === C.CONTROL_MODE.AUTO) {
      this.applyAutoRule(outbound)
    }
    this.deliver(outbound)
  }

  heartbeatRun() {
    if (this.online) {
      this.deliver([this.state()])
    }
  }

  // ------------------------------------------------------------------
  // 内部构造与投递
  // ------------------------------------------------------------------

  applyAutoRule(outbound) {
    const target = (this.motion && !this.bright) ? C.POWER.ON : C.POWER.OFF
    if (target !== this.power) {
      const from = this.power
      this.power = target
      outbound.push(this.event('light_reported_changed', { from, to: target }, { source: 'LOCAL_AUTO' }))
      outbound.push(this.state())
    }
  }

  /** 构造事件（消耗 seq） */
  event(name, data, causedBy) {
    return C.eventToJson(name, this.nextHeader(), data, causedBy)
  }

  /** 构造一次状态推送（消耗 seq，更新 lastStateAt） */
  state() {
    this.lastStateAt = this.now()
    return this.buildState(this.nextSeq())
  }

  buildState(seq) {
    return {
      device_id: this.deviceId,
      boot_id: `sim-${this.deviceId}-b${this.bootCount}`,
      seq,
      uptime_ms: this.now() - this.bootAt,
      sensors: { motion_detected: this.motion, is_bright: this.bright },
      actuators: { light: { reported: { power: this.power } } },
      control_mode: this.mode
    }
  }

  buildGateway() {
    const age = this.now() - this.lastStateAt
    if (!this.online) {
      return { availability: C.AVAILABILITY.OFFLINE, last_state_age_ms: age }
    }
    if (age <= STALE_AFTER_MS) {
      return { availability: C.AVAILABILITY.ONLINE, last_state_age_ms: age }
    }
    return { availability: C.AVAILABILITY.STALE, last_state_age_ms: age }
  }

  nextHeader() {
    return {
      device_id: this.deviceId,
      boot_id: `sim-${this.deviceId}-b${this.bootCount}`,
      seq: this.nextSeq(),
      uptime_ms: this.now() - this.bootAt
    }
  }

  nextSeq() {
    this.seq += 1
    return this.seq
  }

  /** 投递：state → onState；event → onEvent。离线时不投递。 */
  deliver(outbound) {
    if (!this.online) {
      return
    }
    for (const msg of outbound) {
      if (msg && msg.type === 'state') {
        this.onState(msg)
      } else if (msg && msg.type === 'event') {
        this.onEvent(msg)
      }
    }
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

module.exports = { SimulatedDeviceSource }
