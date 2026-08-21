// command_ledger.js —— request_id 台账（契约 §13.1/§14）
//
// 职责：
//   - 记录已发出命令的 request_id、指纹、状态、发送时间；
//   - 幂等：同 id 同内容 → 返回首次结果；同 id 不同内容 → FAILED/REQUEST_ID_CONFLICT；
//   - 超时：发出后超过 COMMAND_RESULT_TIMEOUT_MS（5s）无结果 → UNKNOWN/RESULT_TIMEOUT；
//   - 结果回填：南向 command_result 按 request_id 回填，供等待者消费。
//
// 语义要点（契约 §13.1）：超时不是 FAILED，不得推断成功/失败，只能 UNKNOWN。

'use strict'

const C = require('./contract')

const COMMAND_RESULT_TIMEOUT_MS = 5000

class CommandLedger {
  constructor(opts = {}) {
    this.timeoutMs = opts.timeoutMs || COMMAND_RESULT_TIMEOUT_MS
    this.now = opts.now || (() => Date.now())
    this.entries = new Map() // request_id -> { fingerprint, command, sentAt, status, result }
  }

  /**
   * 注册新命令（幂等检查在 source 层已完成；这里负责超时与结果关联）。
   * @param {object} cmd 已解析 Command
   * @returns {{request_id:string, command:string, sentAt:number}}
   */
  register(cmd) {
    const now = this.now()
    const entry = {
      fingerprint: fingerprintOf(cmd),
      command: cmd.command,
      sentAt: now,
      status: 'PENDING',
      result: null
    }
    this.entries.set(cmd.request_id, entry)
    return { request_id: cmd.request_id, command: cmd.command, sentAt: now }
  }

  /** 南向 command_result 到达：按 request_id 回填。返回是否匹配到挂起命令。 */
  settle(requestId, result) {
    const entry = this.entries.get(requestId)
    if (!entry || entry.status !== 'PENDING') {
      return false
    }
    entry.status = result.status
    entry.result = result
    return true
  }

  /**
   * 查询命令当前结果：
   *   - 已回填 → 返回结果；
   *   - 超时 → 标记 UNKNOWN/RESULT_TIMEOUT 并返回（只转换一次，之后保持）；
   *   - 未超时 → null（调用方继续等待）。
   */
  poll(requestId) {
    const entry = this.entries.get(requestId)
    if (!entry) {
      return null
    }
    if (entry.result !== null) {
      return entry.result
    }
    if (this.now() - entry.sentAt > this.timeoutMs) {
      const unknown = {
        request_id: requestId,
        status: C.TOOL_STATUS.UNKNOWN,
        error: { code: 'RESULT_TIMEOUT', message: 'No command_result received within 5 seconds' }
      }
      entry.status = unknown.status
      entry.result = unknown
      return unknown
    }
    return null
  }

  /** 清理：只移除已终态条目（防止无界增长）。 */
  reap() {
    for (const [id, entry] of this.entries) {
      if (entry.result !== null) {
        this.entries.delete(id)
      }
    }
  }
}

function fingerprintOf(cmd) {
  return `${cmd.command}:${JSON.stringify(cmd.args)}`
}

module.exports = { CommandLedger, COMMAND_RESULT_TIMEOUT_MS, fingerprintOf }
