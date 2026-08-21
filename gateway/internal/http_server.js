// http_server.js —— REST + WebSocket 服务（对齐 harmony/index.ets 冻结的 API）
//
// 冻结接口（DESIGN.md §3.2/§3.3）：
//   GET  /api/v1/devices/{device_id}/snapshot   → DeviceSnapshot
//   POST /api/v1/devices/{device_id}/commands   → Command → ToolExecutionResult
//   POST /api/v1/autonomy/confirm               → {request_id, approved}
//   WS   /api/v1/devices/{device_id}/events     → DeviceEvent / autonomy_request
//
// 本阶段零依赖：REST 用 Node http 模块；WS 用最小握手 + 文本帧实现（无第三方库）。
// 命令结果：5s 超时 → UNKNOWN（契约 §13.1）；幂等由 source 层保证。

'use strict'

const http = require('http')
const crypto = require('crypto')
const C = require('./contract')

const MAX_BODY = 64 * 1024

class GatewayHttpServer {
  /**
   * @param {object} deps {
   *   getSnapshot(deviceId),           -> DeviceSnapshot 对象
   *   sendCommand(cmd),                -> Promise<ToolExecutionResult>（已含幂等/超时语义）
   *   confirmAutonomy(requestId, approved), -> Promise<{ok, reason, ...}>
   *   subscribeEvents(deviceId, cb),   -> 返回退订函数
   *   broadcastAutonomy(payload),      -> 向所有 WS 客户端推送
   * }
   */
  constructor(deps) {
    this.getSnapshot = deps.getSnapshot
    this.sendCommand = deps.sendCommand
    this.confirmAutonomy = deps.confirmAutonomy
    this.subscribeEvents = deps.subscribeEvents
    this.broadcastAutonomy = deps.broadcastAutonomy
    this.wsClients = new Set()
  }

  start(port, host = '127.0.0.1') {
    this.server = http.createServer((req, res) => this.handleRequest(req, res))
    this.server.on('upgrade', (req, socket) => this.handleUpgrade(req, socket))
    return new Promise((resolve) => {
      this.server.listen(port, host, () => resolve(this.server.address()))
    })
  }

  stop() {
    return new Promise((resolve) => {
      for (const ws of this.wsClients) {
        try { ws.end() } catch (e) { /* ignore */ }
      }
      this.wsClients.clear()
      if (this.server) {
        this.server.close(() => resolve())
      } else {
        resolve()
      }
    })
  }

  // ------------------------------------------------------------------
  // REST
  // ------------------------------------------------------------------

  handleRequest(req, res) {
    const url = new URL(req.url, 'http://localhost')
    const path = url.pathname

    // GET /api/v1/devices/{id}/snapshot
    let m = path.match(/^\/api\/v1\/devices\/([^/]+)\/snapshot$/)
    if (m && req.method === 'GET') {
      this.respondJson(res, 200, C.snapshotToJson(this.getSnapshot(m[1])))
      return
    }

    // POST /api/v1/devices/{id}/commands
    m = path.match(/^\/api\/v1\/devices\/([^/]+)\/commands$/)
    if (m && req.method === 'POST') {
      this.readBody(req).then((body) => {
        let cmd
        try {
          cmd = C.commandFromJson(JSON.parse(body))
        } catch (e) {
          this.respondJson(res, 400, { error: { code: 'INVALID_ARGUMENT', message: e.message } })
          return
        }
        if (cmd.device_id !== m[1]) {
          this.respondJson(res, 400, {
            error: { code: 'INVALID_ARGUMENT', message: `path device '${m[1]}' != command device '${cmd.device_id}'` }
          })
          return
        }
        this.sendCommand(cmd).then((result) => {
          this.respondJson(res, 200, C.toolResultToJson(result))
        }).catch((e) => {
          this.respondJson(res, 500, {
            error: { code: 'ACTUATOR_ERROR', message: `gateway internal: ${e.message}` }
          })
        })
      }).catch((e) => this.respondJson(res, 400, { error: { code: 'INVALID_ARGUMENT', message: e.message } }))
      return
    }

    // POST /api/v1/autonomy/confirm
    if (path === '/api/v1/autonomy/confirm' && req.method === 'POST') {
      this.readBody(req).then((body) => {
        let payload
        try {
          payload = JSON.parse(body)
        } catch (e) {
          this.respondJson(res, 400, { error: { code: 'INVALID_ARGUMENT', message: 'invalid JSON' } })
          return
        }
        if (typeof payload.request_id !== 'string' || typeof payload.approved !== 'boolean') {
          this.respondJson(res, 400, { error: { code: 'INVALID_ARGUMENT', message: 'request_id(string) and approved(boolean) required' } })
          return
        }
        this.confirmAutonomy(payload.request_id, payload.approved).then((r) => {
          if (r.ok) {
            this.respondJson(res, 200, { status: 'OK', reason: r.reason })
          } else {
            this.respondJson(res, 404, { error: { code: 'UNKNOWN_DEVICE', message: r.reason } })
          }
        }).catch((e) => this.respondJson(res, 500, { error: { code: 'ACTUATOR_ERROR', message: e.message } }))
      }).catch((e) => this.respondJson(res, 400, { error: { code: 'INVALID_ARGUMENT', message: e.message } }))
      return
    }

    // GET /healthz
    if (path === '/healthz' && req.method === 'GET') {
      this.respondJson(res, 200, { status: 'OK' })
      return
    }

    this.respondJson(res, 404, { error: { code: 'UNSUPPORTED_COMMAND', message: `no route: ${req.method} ${path}` } })
  }

  readBody(req) {
    return new Promise((resolve, reject) => {
      let data = ''
      req.on('data', (chunk) => {
        data += chunk
        if (data.length > MAX_BODY) {
          reject(new Error('body too large'))
          req.destroy()
        }
      })
      req.on('end', () => resolve(data))
      req.on('error', (e) => reject(e))
    })
  }

  respondJson(res, code, obj) {
    const body = JSON.stringify(obj)
    res.writeHead(code, { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) })
    res.end(body)
  }

  // ------------------------------------------------------------------
  // WebSocket（最小实现：RFC6455 握手 + 文本帧）
  // ------------------------------------------------------------------

  handleUpgrade(req, socket) {
    const url = new URL(req.url, 'http://localhost')
    const m = url.pathname.match(/^\/api\/v1\/devices\/([^/]+)\/events$/)
    if (!m || !req.headers['sec-websocket-key']) {
      socket.destroy()
      return
    }
    const accept = crypto
      .createHash('sha1')
      .update(req.headers['sec-websocket-key'] + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11')
      .digest('base64')
    socket.write(
      'HTTP/1.1 101 Switching Protocols\r\n' +
      'Upgrade: websocket\r\n' +
      'Connection: Upgrade\r\n' +
      `Sec-WebSocket-Accept: ${accept}\r\n\r\n`
    )
    this.wsClients.add(socket)
    const unsubscribe = this.subscribeEvents(m[1], (msg) => this.sendWs(socket, msg))
    socket.on('close', () => {
      this.wsClients.delete(socket)
      if (unsubscribe) {
        unsubscribe()
      }
    })
    socket.on('error', () => {
      this.wsClients.delete(socket)
      if (unsubscribe) {
        unsubscribe()
      }
    })
  }

  /** 向单个 WS 客户端发送 JSON 文本帧 */
  sendWs(socket, payload) {
    const body = Buffer.from(JSON.stringify(payload))
    if (body.length > 0xFFFF) {
      // 超长帧用 64-bit length
      const header = Buffer.alloc(10)
      header[0] = 0x81
      header[1] = 127
      header.writeBigUInt64BE(BigInt(body.length), 2)
      socket.write(Buffer.concat([header, body]))
      return
    }
    if (body.length > 125) {
      const header = Buffer.alloc(4)
      header[0] = 0x81
      header[1] = 126
      header.writeUInt16BE(body.length, 2)
      socket.write(Buffer.concat([header, body]))
      return
    }
    const header = Buffer.alloc(2)
    header[0] = 0x81
    header[1] = body.length
    socket.write(Buffer.concat([header, body]))
  }

  /** 向所有 WS 客户端广播（autonomy_request 等） */
  broadcast(payload) {
    for (const ws of this.wsClients) {
      try {
        this.sendWs(ws, payload)
      } catch (e) {
        // 忽略单个客户端失败
      }
    }
  }
}

module.exports = { GatewayHttpServer }
