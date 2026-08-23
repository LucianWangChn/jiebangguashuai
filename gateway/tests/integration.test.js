// integration.test.js —— 产品级集成验证（模拟 Harmony 页面完整交互）
//
// 目标：验证「整个产品软件侧跑得通」：
//   Gateway（模拟源）作为真实服务，页面行为通过**真实 HTTP/WS 协议**驱动：
//   1. 页面轮询 GET /snapshot（页面 POLL_INTERVAL_MS=3s 语义）；
//   2. 页面 POST /commands 发 set_light / set_control_mode；
//   3. WS 订阅 /events 收 DeviceEvent 与 autonomy_request；
//   4. 模拟源驱动传感器变化（PIR/光敏）→ Gateway 本地决策 → 提议自治
//      → 页面 POST /autonomy/confirm 授权 → 命令执行 → 回读确认；
//   5. 与 harmony/index.ets 冻结的字段逐项比对（parseToolResult / parsePush / applySnapshot 语义）。
//
// 证据边界：模拟源软件层验证（仅 E1），非实体闭环（AGENTS.md 规则 2）。
// 运行：node gateway/tests/integration.test.js （独立脚本，非 node --test，避免 spawn EPERM）

'use strict'

const http = require('http')
const C = require('../internal/contract')
const { SimulatedDeviceSource } = require('../internal/simulated_source')
const { CommandLedger } = require('../internal/command_ledger')
const { GatewayDecision } = require('../internal/decision')
const { GatewayHttpServer } = require('../internal/http_server')

const DEVICE_ID = 'room_node_01'
const PORT = 18081
const BASE = `http://127.0.0.1:${PORT}`
const EXPECTED_CHECKS = 21
let failures = 0
let checks = 0

function check(ok, name, detail) {
  checks += 1
  if (ok) {
    console.log(`[PASS] ${name}`)
  } else {
    failures += 1
    console.log(`[FAIL] ${name}${detail ? ' :: ' + detail : ''}`)
  }
}

// ---- HTTP 客户端（模拟页面 AgentClient.httpGet/httpPost）----
function httpGet(path) {
  return new Promise((resolve, reject) => {
    http.get(BASE + path, (res) => {
      let data = ''
      res.on('data', (c) => { data += c })
      res.on('end', () => {
        if (res.statusCode === 200) resolve(data)
        else reject(new Error(`HTTP ${res.statusCode}: ${data}`))
      })
    }).on('error', reject)
  })
}

function httpPost(path, body) {
  return new Promise((resolve, reject) => {
    const payload = typeof body === 'string' ? body : JSON.stringify(body)
    const req = http.request(BASE + path, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(payload) }
    }, (res) => {
      let data = ''
      res.on('data', (c) => { data += c })
      res.on('end', () => resolve({ code: res.statusCode, text: data }))
    })
    req.on('error', reject)
    req.end(payload)
  })
}

// ---- 页面 parseToolResult 语义（与 index.ets 一致）----
function parseToolResult(txt) {
  const raw = JSON.parse(txt)
  return {
    request_id: raw.request_id,
    status: raw.status,
    result: raw.result !== undefined && raw.result !== null ? raw.result : null,
    error: raw.error !== undefined && raw.error !== null
      ? { code: raw.error.code, message: raw.error.message } : null
  }
}

// ---- WS 客户端（页面 AgentClient.subscribeEvents 语义）----
function openWs(path) {
  return new Promise((resolve, reject) => {
    const ws = new WebSocket(`ws://127.0.0.1:${PORT}` + path)
    ws.onopen = () => resolve(ws)
    ws.onerror = (e) => reject(new Error('ws error'))
  })
}

async function stopIntegrationServer(server, ws) {
  const clientClosed = new Promise((resolve) => {
    if (ws.readyState === WebSocket.CLOSED) {
      resolve()
      return
    }
    ws.addEventListener('close', resolve, { once: true })
  })

  try { ws.close() } catch (e) { /* cleanup continues below */ }

  // The reference server implements only outbound WS text frames; it does not
  // complete the RFC6455 close handshake. Destroy the test-owned upgraded
  // sockets so server.close() can deterministically invoke its callback.
  for (const socket of server.wsClients) {
    try { socket.destroy() } catch (e) { /* cleanup continues below */ }
  }

  await Promise.race([
    Promise.all([server.stop(), clientClosed]),
    sleep(2000).then(() => { throw new Error('integration server did not stop within 2 seconds') })
  ])
}

async function main() {
  // ------------------------------------------------------------------
  // 组装 Gateway（与 gateway.js 相同的组装逻辑，进程内）
  // ------------------------------------------------------------------
  const ledger = new CommandLedger()
  const eventSubscribers = new Set()
  const authBroadcast = []

  const decision = new GatewayDecision({
    deviceId: DEVICE_ID,
    sendCommand: (cmd) => sendCommand(cmd),
    notifyAutonomyRequest: (payload) => {
      authBroadcast.push(payload)
      for (const cb of eventSubscribers) { try { cb(payload) } catch (e) {} }
    },
    getSnapshot: () => source.getSnapshot()
  })

  function subscribeEvents(deviceIdArg, cb) {
    if (deviceIdArg !== DEVICE_ID) return () => {}
    eventSubscribers.add(cb)
    return () => eventSubscribers.delete(cb)
  }

  const source = new SimulatedDeviceSource({
    deviceId: DEVICE_ID,
    onState: (state) => {
      decision.updateState({ device: state, gateway: source.getSnapshot().gateway })
    },
    onEvent: (ev) => {
      for (const cb of eventSubscribers) { try { cb(ev) } catch (e) {} }
      decision.onDeviceEvent(ev)
    },
    onCommandResult: () => {}
  })

  async function sendCommand(cmd) {
    ledger.register(cmd)
    const result = await source.sendCommand(cmd)
    ledger.settle(cmd.request_id, result)
    return result
  }

  const server = new GatewayHttpServer({
    getSnapshot: (id) => {
      if (id !== DEVICE_ID) throw new C.ContractError(`unknown device '${id}'`)
      return source.getSnapshot()
    },
    sendCommand,
    confirmAutonomy: (rid, approved) => decision.confirm(rid, approved),
    subscribeEvents,
    broadcastAutonomy: () => {}
  })

  const addr = await server.start(PORT)
  source.start()
  console.log(`[integration] gateway up at ${BASE} (simulated source, port=${addr.port})`)

  // ------------------------------------------------------------------
  // 1. 页面初始轮询：GET /snapshot
  // ------------------------------------------------------------------
  console.log('--- 1) 页面轮询 snapshot ---')
  const snapTxt = await httpGet(`/api/v1/devices/${DEVICE_ID}/snapshot`)
  const snap = JSON.parse(snapTxt)
  check(snap.device.control_mode === 'AUTO', 'snapshot: control_mode=AUTO')
  check(snap.device.actuators.light.reported.power === 'OFF', 'snapshot: power=OFF')
  check(snap.gateway.availability === 'ONLINE', 'snapshot: availability=ONLINE')
  check(snap.device.schema_version === '0.1-rc1' && snap.device.type === 'state', 'snapshot: 契约头字段')

  // ------------------------------------------------------------------
  // 2. 页面发 set_light（AUTO 下 → MODE_CONFLICT，页面应回滚并提示）
  // ------------------------------------------------------------------
  console.log('--- 2) 页面命令 set_light（AUTO）---')
  const r1 = await httpPost(`/api/v1/devices/${DEVICE_ID}/commands`, {
    schema_version: '0.1-rc1', type: 'command', request_id: 'ui-1',
    device_id: DEVICE_ID, command: 'set_light', args: { power: 'ON' }
  })
  const tr1 = parseToolResult(r1.text)
  check(tr1.status === 'FAILED' && tr1.error.code === 'MODE_CONFLICT', 'AUTO set_light -> FAILED/MODE_CONFLICT')
  const snapAfter1 = JSON.parse(await httpGet(`/api/v1/devices/${DEVICE_ID}/snapshot`))
  check(snapAfter1.device.actuators.light.reported.power === 'OFF', 'MODE_CONFLICT 不改变灯')

  // ------------------------------------------------------------------
  // 3. WS 订阅（页面 aboutToAppear 行为）
  // ------------------------------------------------------------------
  console.log('--- 3) WS 事件订阅 ---')
  const ws = await openWs(`/api/v1/devices/${DEVICE_ID}/events`)
  const wsEvents = []
  ws.onmessage = (ev) => {
    try { wsEvents.push(JSON.parse(ev.data)) } catch (e) {}
  }
  check(true, 'WS 连接成功')

  // ------------------------------------------------------------------
  // 4. 页面切 REMOTE → set_light ON → 回读
  // ------------------------------------------------------------------
  console.log('--- 4) 页面命令 set_control_mode(REMOTE) + set_light(ON) ---')
  const r2 = await httpPost(`/api/v1/devices/${DEVICE_ID}/commands`, {
    schema_version: '0.1-rc1', type: 'command', request_id: 'ui-2',
    device_id: DEVICE_ID, command: 'set_control_mode', args: { mode: 'REMOTE' }
  })
  const tr2 = parseToolResult(r2.text)
  check(tr2.status === 'SUCCESS', 'set_control_mode(REMOTE) -> SUCCESS')
  const r3 = await httpPost(`/api/v1/devices/${DEVICE_ID}/commands`, {
    schema_version: '0.1-rc1', type: 'command', request_id: 'ui-3',
    device_id: DEVICE_ID, command: 'set_light', args: { power: 'ON' }
  })
  const tr3 = parseToolResult(r3.text)
  check(tr3.status === 'SUCCESS', 'REMOTE set_light(ON) -> SUCCESS')
  const snap3 = JSON.parse(await httpGet(`/api/v1/devices/${DEVICE_ID}/snapshot`))
  check(snap3.device.actuators.light.reported.power === 'ON', '回读 power=ON')
  check(snap3.device.control_mode === 'REMOTE', '回读 mode=REMOTE')

  // ------------------------------------------------------------------
  // 5. 模拟源驱动传感器变化 → Gateway 决策 → 提议自治
  //    （REMOTE 下：motion=true && bright=false → 提议开灯；先造暗+有人场景）
  // ------------------------------------------------------------------
  console.log('--- 5) 传感器事件驱动 Gateway 决策 ---')
  // 先关灯，再模拟「有人 + 昏暗」（事件由模拟源产生，经 WS 推送 + 决策）
  await httpPost(`/api/v1/devices/${DEVICE_ID}/commands`, {
    schema_version: '0.1-rc1', type: 'command', request_id: 'ui-4',
    device_id: DEVICE_ID, command: 'set_light', args: { power: 'OFF' }
  })
  source.simulateBrightness(false) // 环境变暗 → brightness_changed
  source.simulateMotionDetected(true) // 有人 → motion_changed
  await sleep(200)
  check(authBroadcast.length === 1, 'Gateway 提议自治执行（autonomy_request 生成）')
  const authReq = authBroadcast[0]
  check(authReq.kind === 'autonomy_request' && authReq.request_id.length > 0,
    'autonomy_request 含 request_id')
  const wsEventNames = wsEvents.map((e) => e.name || e.kind)
  check(wsEventNames.includes('brightness_changed'), 'WS 收到 brightness_changed')
  check(wsEventNames.includes('motion_changed'), 'WS 收到 motion_changed')

  // ------------------------------------------------------------------
  // 6. 页面授权（POST /autonomy/confirm approved=true）→ 执行 → 回读
  // ------------------------------------------------------------------
  console.log('--- 6) 页面授权自治执行 ---')
  const auth1 = await httpPost('/api/v1/autonomy/confirm', { request_id: authReq.request_id, approved: true })
  check(auth1.code === 200, 'autonomy/confirm -> 200')
  const snap6 = JSON.parse(await httpGet(`/api/v1/devices/${DEVICE_ID}/snapshot`))
  check(snap6.device.actuators.light.reported.power === 'ON',
    `授权后回读 power=ON（实际 ${snap6.device.actuators.light.reported.power}）`)

  // ------------------------------------------------------------------
  // 7. 拒绝路径：再次触发提议并拒绝，灯不变
  // ------------------------------------------------------------------
  console.log('--- 7) 拒绝授权路径 ---')
  await httpPost(`/api/v1/devices/${DEVICE_ID}/commands`, {
    schema_version: '0.1-rc1', type: 'command', request_id: 'ui-5',
    device_id: DEVICE_ID, command: 'set_light', args: { power: 'OFF' }
  })
  source.simulateMotionDetected(false)
  source.simulateMotionDetected(true)
  await sleep(200)
  const authReq2 = authBroadcast[authBroadcast.length - 1]
  check(authBroadcast.length === 2, '第二次提议生成')
  await httpPost('/api/v1/autonomy/confirm', { request_id: authReq2.request_id, approved: false })
  const snap7 = JSON.parse(await httpGet(`/api/v1/devices/${DEVICE_ID}/snapshot`))
  check(snap7.device.actuators.light.reported.power === 'OFF', '拒绝后灯保持 OFF（不越权）')

  // ------------------------------------------------------------------
  // 8. 页面 STALE/OFFLINE 防护（契约 §5）：离线后命令应失败
  // ------------------------------------------------------------------
  console.log('--- 8) 离线防护 ---')
  source.simulateOffline()
  const snap8 = JSON.parse(await httpGet(`/api/v1/devices/${DEVICE_ID}/snapshot`))
  check(snap8.gateway.availability === 'OFFLINE', '离线 -> availability=OFFLINE')
  const r8 = await httpPost(`/api/v1/devices/${DEVICE_ID}/commands`, {
    schema_version: '0.1-rc1', type: 'command', request_id: 'ui-6',
    device_id: DEVICE_ID, command: 'set_light', args: { power: 'ON' }
  })
  const tr8 = parseToolResult(r8.text)
  check(tr8.status === 'FAILED' && tr8.error.code === 'DEVICE_OFFLINE', '离线命令 -> DEVICE_OFFLINE')
  source.simulateOnline()

  // ------------------------------------------------------------------
  // 清理
  // ------------------------------------------------------------------
  source.stop()
  await stopIntegrationServer(server, ws)

  console.log('----')
  if (checks !== EXPECTED_CHECKS) {
    failures += 1
    console.log(`[FAIL] terminal check count: expected ${EXPECTED_CHECKS}, got ${checks}`)
  } else {
    console.log(`[INFO] terminal check count=${checks}`)
  }
  if (failures === 0) {
    console.log(`ALL INTEGRATION CHECKS PASSED (${checks}/${EXPECTED_CHECKS}, 0 failures)`)
    process.exit(0)
  }
  console.log(`${failures} INTEGRATION CHECK(S) FAILED`)
  process.exit(failures)
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

main().catch((e) => {
  console.error('[integration] fatal:', e)
  process.exit(99)
})
