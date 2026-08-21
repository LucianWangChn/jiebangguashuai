// gateway.js —— Gateway 公共入口（唯一入口，DESIGN.md §4）
//
// 用法：
//   node gateway.js                       # 默认：模拟源，端口 8080
//   node gateway.js --port 9090 --device room_node_01
//   node gateway.js --source simulated
//
// 组装：
//   SimulatedDeviceSource（南向）→ CommandLedger（request_id/超时）→ GatewayDecision（本地规则）
//   → GatewayHttpServer（北向 REST + WS）
//
// 真实 IoTDA 源（internal/iotda_source.js）为后续任务；当前默认模拟源，
// 保证无硬件/无云端环境下最小闭环可复现（证据等级 E1/E2，非实体闭环）。

'use strict'

const path = require('path')
const fs = require('fs')
const C = require('./internal/contract')
const { SimulatedDeviceSource } = require('./internal/simulated_source')
const { CommandLedger } = require('./internal/command_ledger')
const { GatewayDecision } = require('./internal/decision')
const { GatewayHttpServer } = require('./internal/http_server')

function parseArgs(argv) {
  const args = { port: 8080, deviceId: 'room_node_01', source: 'simulated', config: null }
  for (let i = 2; i < argv.length; i++) {
    const a = argv[i]
    if (a === '--port') { args.port = parseInt(argv[++i], 10) }
    else if (a === '--device') { args.deviceId = argv[++i] }
    else if (a === '--source') { args.source = argv[++i] }
    else if (a === '--config') { args.config = argv[++i] }
  }
  return args
}

function loadConfig(configPath) {
  if (!configPath) {
    return {}
  }
  try {
    return JSON.parse(fs.readFileSync(configPath, 'utf8'))
  } catch (e) {
    console.warn(`[gateway] config '${configPath}' unreadable (${e.message}); using defaults`)
    return {}
  }
}

async function main() {
  const args = parseArgs(process.argv)
  const cfg = loadConfig(args.config)
  const port = cfg.port || args.port
  const deviceId = cfg.deviceId || args.deviceId
  const sourceKind = cfg.source || args.source

  const ledger = new CommandLedger()
  const decision = new GatewayDecision({
    deviceId,
    sendCommand: (cmd) => sendCommand(cmd),
    notifyAutonomyRequest: (payload) => server.broadcast(payload),
    getSnapshot: () => source.getSnapshot()
  })

  // 事件订阅（WS 推送 + 决策触发）
  const eventSubscribers = new Set()
  function subscribeEvents(deviceIdArg, cb) {
    if (deviceIdArg !== deviceId) {
      return () => {}
    }
    eventSubscribers.add(cb)
    return () => eventSubscribers.delete(cb)
  }

  function broadcast(payload) {
    for (const cb of eventSubscribers) {
      try { cb(payload) } catch (e) { /* ignore */ }
    }
  }

  // 南向 source：模拟源（默认）
  let source
  if (sourceKind === 'simulated') {
    source = new SimulatedDeviceSource({
      deviceId,
      onState: (state) => {
        decision.updateState({ device: state, gateway: source.getSnapshot().gateway })
      },
      onEvent: (ev) => {
        broadcast(ev)
        decision.onDeviceEvent(ev)
      },
      onCommandResult: () => {}
    })
  } else {
    console.error(`[gateway] unknown source '${sourceKind}' (only 'simulated' implemented)`)
    process.exit(2)
  }

  /** 发命令：注册台账 → source.sendCommand → 结果回填。幂等/超时由 source 与 ledger 保证。 */
  async function sendCommand(cmd) {
    ledger.register(cmd)
    const result = await source.sendCommand(cmd)
    ledger.settle(cmd.request_id, result)
    return result
  }

  const server = new GatewayHttpServer({
    getSnapshot: (deviceIdArg) => {
      if (deviceIdArg !== deviceId) {
        throw new C.ContractError(`unknown device '${deviceIdArg}' (gateway manages '${deviceId}')`)
      }
      return source.getSnapshot()
    },
    sendCommand,
    confirmAutonomy: (requestId, approved) => decision.confirm(requestId, approved),
    subscribeEvents,
    broadcastAutonomy: broadcast
  })

  source.start()
  const addr = await server.start(port)
  console.log(`[gateway] started source=${sourceKind} device=${deviceId} http://127.0.0.1:${addr.port}`)
  console.log(`[gateway] snapshot: GET /api/v1/devices/${deviceId}/snapshot`)
  console.log(`[gateway] command:  POST /api/v1/devices/${deviceId}/commands`)
  console.log(`[gateway] autonomy: POST /api/v1/autonomy/confirm`)
  console.log(`[gateway] events:   WS /api/v1/devices/${deviceId}/events`)

  // 优雅退出
  process.on('SIGINT', async () => {
    console.log('\n[gateway] stopping...')
    source.stop()
    await server.stop()
    process.exit(0)
  })
}

if (require.main === module) {
  main().catch((e) => {
    console.error('[gateway] fatal:', e)
    process.exit(1)
  })
}

module.exports = { main }
