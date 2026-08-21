// decision.js —— Gateway 本地规则（最小闭环兜底决策者）
//
// 职责：设备上报 motion_changed（且 is_bright=false）时，提议 set_light(ON)；
// 经 /autonomy/confirm 授权后执行。这是**最小闭环的临时决策者**，不是 Agent 自治
// （DESIGN.md §2.1）：页面来源标注 gateway_local_rule，证据等级不超过 E2（模拟）。
//
// 语义：
//   - 仅在设备 REMOTE 模式下提议（AUTO 模式设备本地规则权威，Gateway 不越权）；
//   - 与 agent/planner 的规则一致：motion=true && !is_bright → ON，否则 OFF；
//   - 提议产生 autonomy_request 事件（经 WS 推给页面）；授权通过后发送命令。

'use strict'

const C = require('./contract')

class GatewayDecision {
  /**
   * @param {object} opts { sendCommand, notifyAutonomyRequest, onState, deviceId, policy, getSnapshot? }
   *   sendCommand(cmd) -> Promise<ToolExecutionResult>（发往 source）
   *   notifyAutonomyRequest(payload) -> void（推给 WS 客户端）
   *   getSnapshot() -> DeviceSnapshot（可选；决策前刷新最新状态，避免事件/状态投递顺序导致滞后）
   */
  constructor(opts) {
    this.deviceId = opts.deviceId || 'room_node_01'
    this.sendCommand = opts.sendCommand
    this.notifyAutonomyRequest = opts.notifyAutonomyRequest
    this.onState = opts.onState
    this.getSnapshot = opts.getSnapshot || null
    this.lastState = null
    this.pendingRequest = null // { request_id, target }
    this.nextAuthSeq = 0
  }

  /** 由 Gateway 注入最新快照（供决策读取） */
  updateState(snapshot) {
    this.lastState = snapshot
  }

  /**
   * 处理南向事件（motion_changed / brightness_changed）。
   * 决策前优先用 getSnapshot() 刷新最新状态（契约语义：不得用滞后事实做决策）。
   * @returns {string|null} 决策结果描述（用于测试断言），无动作返回 null
   */
  onDeviceEvent(ev) {
    if (ev.name !== 'motion_changed' && ev.name !== 'brightness_changed') {
      return null
    }
    if (this.getSnapshot) {
      try {
        this.lastState = this.getSnapshot()
      } catch (e) {
        return null
      }
    }
    if (!this.lastState) {
      return null
    }
    const mode = this.lastState.device.control_mode
    if (mode !== C.CONTROL_MODE.REMOTE) {
      // AUTO：设备本地规则权威；Gateway 不越权（与 agent 绝对规则一致）
      return 'noop_auto_mode'
    }
    const motion = this.lastState.device.sensors.motion_detected
    const bright = this.lastState.device.sensors.is_bright
    const current = this.lastState.device.actuators.light.reported.power
    const desired = (motion && !bright) ? C.POWER.ON : C.POWER.OFF
    if (current === desired) {
      return 'noop_already_satisfied'
    }
    // 提议自治执行（REMOTE 下：motion=true && !bright → ON；否则 OFF）
    this.pendingRequest = {
      request_id: `gw-${this.deviceId}-auth-${++this.nextAuthSeq}`,
      target: desired
    }
    const desc = desired === C.POWER.ON
      ? '检测到有人且环境昏暗，Agent 提议：开灯。'
      : '环境已满足或无人，Agent 提议：关灯。'
    this.notifyAutonomyRequest({
      kind: 'autonomy_request',
      request_id: this.pendingRequest.request_id,
      description: desc
    })
    return `proposed_${desired}`
  }

  /** 授权确认入口：/autonomy/confirm。返回执行结果描述。 */
  async confirm(requestId, approved) {
    if (!this.pendingRequest || this.pendingRequest.request_id !== requestId) {
      return { ok: false, reason: 'unknown_request_id' }
    }
    const req = this.pendingRequest
    this.pendingRequest = null
    if (!approved) {
      return { ok: true, reason: 'rejected', target: req.target }
    }
    // 授权通过：确保 REMOTE（幂等）后发送目标命令
    const modeResult = await this.sendCommand({
      request_id: `gw-${this.deviceId}-mode-${++this.nextAuthSeq}`,
      device_id: this.deviceId,
      command: 'set_control_mode',
      args: { mode: C.CONTROL_MODE.REMOTE }
    })
    const lightResult = await this.sendCommand({
      request_id: `gw-${this.deviceId}-light-${++this.nextAuthSeq}`,
      device_id: this.deviceId,
      command: 'set_light',
      args: { power: req.target }
    })
    return { ok: true, reason: 'executed', target: req.target, mode: modeResult, light: lightResult }
  }
}

module.exports = { GatewayDecision }
