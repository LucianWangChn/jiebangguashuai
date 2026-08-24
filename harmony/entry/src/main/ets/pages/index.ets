// index.ets —— OpenHarmony 人机交互主页面（Agent 控制台）
//
// 依赖契约：book/contracts/DEVICE_CONTRACT.md（v0.1-rc1）
//   - DeviceSnapshot = { device: DeviceState, gateway: GatewayState }（契约 §15.1 / agent/src/contract/snapshot.cj）
//   - DeviceState.sensors.{motion_detected, is_bright}、actuators.light.reported.power、control_mode（契约 §4）
//   - GatewayState.availability ∈ {ONLINE, STALE, OFFLINE}；last_state_age_ms > 15000 → STALE（契约 §5）
//   - 事件（契约 §7.5）：motion_changed / brightness_changed / light_reported_changed / control_mode_changed
//   - 命令（契约 §10/§11）：set_light(power) / set_control_mode(mode)
//   - ToolExecutionResult.status ∈ {SUCCESS, FAILED, UNKNOWN}（契约 §16）；5s 超时 → UNKNOWN（契约 §13.1）
//
// 与 Agent 的通信接口（连接 agent/src/api/agent_http_server.cj 的 Agent HTTP API 中转层；
// 真实传输契约见 book/contracts/AGENT_GATEWAY_MAPPING.md）：
//   GET  {base}/api/v1/devices/{device_id}/snapshot   → DeviceSnapshot JSON
//   POST {base}/api/v1/devices/{device_id}/commands   → body: Command JSON → ToolExecutionResult JSON
//   POST {base}/api/v1/autonomy/confirm               → body: {request_id, approved}（正式自治链未建立时返回 501）
//   SSE  {base}/api/v1/devices/{device_id}/events     → DeviceEvent JSON 推送（Agent API 转发正式 Gateway SSE）
//
// 交互状态机（页面侧，与 agent 侧绝对规则一致）：
//   开灯：乐观更新 → SENDING(执行中…) → SUCCESS 保持 / FAILED 回滚 / UNKNOWN 标记未知后回读确认（契约 §13.1/§14.3）
//   模式切换：AlertDialog 确认 → SENDING → 结果回写
//   收到事件：日志追加 + 对应传感器卡片闪烁
//   自治执行：CustomDialog 授权确认 → /autonomy/confirm（正式链未建立时 501，UI 如实提示）
//   离线/陈旧：红色/黄色横幅；STALE/OFFLINE 禁止发起控制操作（契约 §5）
//   AUTO 模式 set_light → MODE_CONFLICT：UI 回滚并提示先切 REMOTE（契约 §8.1/§10.2）
//
// 集成要求（DevEco Studio 工程）：
//   - module.json5 声明 "requestPermissions": [{ "name": "ohos.permission.INTERNET" }]；
//   - 开发期 http 明文需网络 security config（cleartextTrafficPermitted=true）或使用 https；
//   - EntryAbility 的 "pages": ["pages/index"]；
//   - API < 12 时把 `import { BusinessError } from '@kit.BasicServicesKit'` 换成 '@ohos.base'。
//   - AGENT_API_BASE 需按真实 Agent 服务地址配置（真机不能用 127.0.0.1，请填局域网地址）。
//
// 诚实性声明：演示模式（demoMode=true）为本地模拟，界面明确标注，不代表实体闭环（AGENTS.md 规则 2）。

import http from '@ohos.net.http'
import promptAction from '@ohos.promptAction'

// ---------------------------------------------------------------------------
// 常量
// ---------------------------------------------------------------------------
const AGENT_API_BASE: string = 'http://127.0.0.1:8080' // Agent HTTP API（agent/src/api/agent_http_server.cj）；真机请填局域网地址
const DEVICE_ID: string = 'room_node_01'               // 契约示例默认设备
const POLL_INTERVAL_MS: number = 3000                  // 轮询周期（需求：每 3 秒刷新）
const COMMAND_TIMEOUT_MS: number = 5000                // 命令超时（契约 §14.2）
const STALE_AGE_MS: number = 15000                     // 陈旧阈值（契约 §5）
const MAX_LOG_ITEMS: number = 10                       // 事件日志条数（最近 10 条）

const STATUS_ONLINE: string = 'ONLINE'
const STATUS_STALE: string = 'STALE'
const STATUS_OFFLINE: string = 'OFFLINE'
const STATUS_UNKNOWN: string = 'UNKNOWN'

// ---------------------------------------------------------------------------
// 数据模型（与契约 §4/§5/§7/§9/§16 对应）
// ---------------------------------------------------------------------------
interface LightReported {
  power: string // 'ON' | 'OFF'
}

interface LightActuator {
  reported: LightReported
}

interface ActuatorsState {
  light: LightActuator
}

interface SensorsState {
  motion_detected: boolean
  is_bright: boolean
}

interface DeviceStateMsg {
  schema_version: string
  type: string
  device_id: string
  boot_id: string
  seq: number
  uptime_ms: number
  sensors: SensorsState
  actuators: ActuatorsState
  control_mode: string // 'AUTO' | 'REMOTE'
}

interface GatewayStateMsg {
  availability: string        // 'ONLINE' | 'STALE' | 'OFFLINE'
  last_state_age_ms: number
  received_at?: string        // 契约 §5：可选字段
}

interface Snapshot {
  device: DeviceStateMsg
  gateway: GatewayStateMsg
}

interface ChangeData {
  from: boolean | string
  to: boolean | string
}

// WS 推送：DeviceEvent（kind=event）或自治执行请求（kind=autonomy_request）
interface PushMessage {
  kind: string
  name: string               // event 名：motion_changed 等
  data: ChangeData | null
  request_id: string
  description: string
}

interface ToolError {
  code: string
  message: string
}

// Tool 成功结果的 reported 载荷（契约 §16）：set_light → { light: { power } }；set_control_mode → { control_mode }
interface ToolReportedPayload {
  light?: LightReported
  control_mode?: string
}

interface ToolSuccessPayload {
  reported: ToolReportedPayload
}

interface ToolResult {
  request_id: string
  status: string             // 'SUCCESS' | 'FAILED' | 'UNKNOWN'
  result: ToolSuccessPayload | null
  error: ToolError | null
}

// 命令请求体（契约 §9/§10/§11）：用于 JSON.stringify 前的具名类型
interface SetLightArgs {
  power: string
}

interface SetControlModeArgs {
  mode: string
}

interface CommandBody {
  schema_version: string
  type: string
  request_id: string
  device_id: string
  command: string
  args: SetLightArgs | SetControlModeArgs
}

// 自治授权确认请求体
interface AutonomyConfirmBody {
  request_id: string
  approved: boolean
}

interface EventLogItem {
  time: string   // HH:MM:SS
  kind: string   // EVENT / CMD / AUTH / SYSTEM
  content: string
}

// 授权弹窗内容载体（对象引用传入 @CustomDialog，打开时读取最新字段）
class AuthRequest {
  title: string = '自治执行确认'
  message: string = ''
  requestId: string = ''
}

// ---------------------------------------------------------------------------
// DemoAgent —— 本地演示模拟（仅 demoMode=true 时使用，界面明确标注「演示模式」）
// 行为对齐 MockDeviceAdapter（契约 §17）：AUTO 规则 / MODE_CONFLICT / REMOTE 控制。
// ---------------------------------------------------------------------------
class DemoAgent {
  private static inst: DemoAgent | null = null

  static get(): DemoAgent {
    if (DemoAgent.inst === null) {
      DemoAgent.inst = new DemoAgent()
    }
    return DemoAgent.inst
  }

  private mode: string = 'AUTO'
  private power: string = 'OFF'
  private motion: boolean = false
  private bright: boolean = true
  private seq: number = 0
  private listeners: ((msg: PushMessage) => void)[] = []

  getSnapshot(deviceId: string): Promise<Snapshot> {
    return new Promise<Snapshot>((resolve: (s: Snapshot) => void) => {
      setTimeout(() => {
        this.seq = this.seq + 1
        const sensors: SensorsState = { motion_detected: this.motion, is_bright: this.bright }
        const reported: LightReported = { power: this.power }
        const light: LightActuator = { reported: reported }
        const actuators: ActuatorsState = { light: light }
        const device: DeviceStateMsg = {
          schema_version: '0.1-rc1',
          type: 'state',
          device_id: deviceId,
          boot_id: 'demo-boot-id',
          seq: this.seq,
          uptime_ms: this.seq * 1000,
          sensors: sensors,
          actuators: actuators,
          control_mode: this.mode
        }
        const gateway: GatewayStateMsg = { availability: 'ONLINE', last_state_age_ms: 200, received_at: '' }
        const snap: Snapshot = { device: device, gateway: gateway }
        resolve(snap)
      }, 200)
    })
  }

  setLight(deviceId: string, power: string, requestId: string): Promise<ToolResult> {
    return new Promise<ToolResult>((resolve: (r: ToolResult) => void) => {
      setTimeout(() => {
        if (this.mode !== 'REMOTE') {
          const err: ToolError = { code: 'MODE_CONFLICT', message: 'set_light is not allowed while control_mode=AUTO' }
          const r: ToolResult = {
            request_id: requestId,
            status: 'FAILED',
            result: null,
            error: err
          }
          resolve(r)
          return
        }
        const from = this.power
        this.power = power
        this.emitEvent('light_reported_changed', from, power)
        const lightReported: LightReported = { power: power }
        const reportedPayload: ToolReportedPayload = { light: lightReported }
        const success: ToolSuccessPayload = { reported: reportedPayload }
        const r: ToolResult = {
          request_id: requestId,
          status: 'SUCCESS',
          result: success,
          error: null
        }
        resolve(r)
      }, 300)
    })
  }

  setControlMode(deviceId: string, mode: string, requestId: string): Promise<ToolResult> {
    return new Promise<ToolResult>((resolve: (r: ToolResult) => void) => {
      setTimeout(() => {
        const from = this.mode
        this.mode = mode
        this.emitEvent('control_mode_changed', from, mode)
        // REMOTE → AUTO：立即按本地规则重算（契约 §8.3）
        if (mode === 'AUTO') {
          this.applyAutoRule()
        }
        const reportedPayload: ToolReportedPayload = { control_mode: mode }
        const success: ToolSuccessPayload = { reported: reportedPayload }
        const r: ToolResult = {
          request_id: requestId,
          status: 'SUCCESS',
          result: success,
          error: null
        }
        resolve(r)
      }, 300)
    })
  }

  confirmAutonomy(requestId: string, approved: boolean): Promise<boolean> {
    return new Promise<boolean>((resolve: (ok: boolean) => void) => {
      setTimeout(() => {
        if (approved) {
          const fromMode = this.mode
          this.mode = 'REMOTE'
          this.emitEvent('control_mode_changed', fromMode, 'REMOTE')
          const fromPower = this.power
          this.power = 'ON'
          this.emitEvent('light_reported_changed', fromPower, 'ON')
        }
        resolve(true)
      }, 300)
    })
  }

  // ---- 演示触发（按钮调用）----
  simulateMotionEvent(): void {
    const from = this.motion
    this.motion = !this.motion
    this.emitEvent('motion_changed', from, this.motion)
    if (this.mode === 'AUTO') {
      this.applyAutoRule()
    }
  }

  simulateAutonomyRequest(): void {
    for (const cb of this.listeners) {
      const msg: PushMessage = {
        kind: 'autonomy_request',
        name: '',
        data: null,
        request_id: 'auth-demo-' + new Date().getTime().toString(),
        description: '检测到有人且环境昏暗，Agent 提议：切换到 REMOTE 并开灯。'
      }
      cb(msg)
    }
  }

  subscribe(cb: (msg: PushMessage) => void): void {
    this.listeners.push(cb)
  }

  unsubscribe(cb: (msg: PushMessage) => void): void {
    const idx = this.listeners.indexOf(cb)
    if (idx >= 0) {
      this.listeners.splice(idx, 1)
    }
  }

  // ---- 内部 ----
  private applyAutoRule(): void {
    // AUTO 规则：motion && !bright → ON，否则 OFF（契约 §8.1 / §17.1）
    const target: string = (this.motion && !this.bright) ? 'ON' : 'OFF'
    if (target !== this.power) {
      const from = this.power
      this.power = target
      this.emitEvent('light_reported_changed', from, target)
    }
  }

  private emitEvent(name: string, from: boolean | string, to: boolean | string): void {
    const data: ChangeData = { from: from, to: to }
    const ev: PushMessage = {
      kind: 'event',
      name: name,
      data: data,
      request_id: '',
      description: ''
    }
    for (const cb of this.listeners) {
      cb(ev)
    }
  }
}

// ---------------------------------------------------------------------------
// AgentClient —— 页面与 Agent 的通信封装（HTTP 命令 + WS 事件推送）
// ---------------------------------------------------------------------------
class AgentClient {
  static base: string = AGENT_API_BASE
  static demo: boolean = false
  // SSE 事件订阅（Agent HTTP API 转发正式 Gateway 的 DeviceEvent；stdx 无 WebSocket server）
  static sseRequest: http.HttpRequest | null = null
  static sseBuffer: string = ''                        // SSE 分片缓冲（事件可跨 TCP 分片）
  static sseGeneration: number = 0                     // 订阅代数：递增使旧连接异步回调失效
  static sseReconnectAttempt: number = 0               // 当前重连尝试次数（有界退避）
  static sseReconnectTimer: number = -1                // 重连定时器句柄
  // 当前事件回调引用：demo 与 SSE 模式共用，退订时用同一引用移除（防止 listener 泄漏）
  static uiCallback: ((msg: PushMessage) => void) | null = null

  static configure(baseUrl: string, demo: boolean): void {
    AgentClient.base = baseUrl
    AgentClient.demo = demo
  }

  // ---- 只读快照：get_state（契约 §15.1）----
  static getSnapshot(deviceId: string): Promise<Snapshot> {
    if (AgentClient.demo) {
      return DemoAgent.get().getSnapshot(deviceId)
    }
    return AgentClient.httpGet('/api/v1/devices/' + deviceId + '/snapshot').then((txt: string) => {
      return JSON.parse(txt) as Snapshot
    })
  }

  // ---- set_light（契约 §10 / §15.2）----
  static setLight(deviceId: string, power: string): Promise<ToolResult> {
    const requestId: string = AgentClient.genRequestId()
    if (AgentClient.demo) {
      return DemoAgent.get().setLight(deviceId, power, requestId)
    }
    const args: SetLightArgs = { power: power }
    const cmdBody: CommandBody = {
      schema_version: '0.1-rc1',
      type: 'command',
      request_id: requestId,
      device_id: deviceId,
      command: 'set_light',
      args: args
    }
    const cmd: string = JSON.stringify(cmdBody)
    const raw: Promise<ToolResult> = AgentClient.httpPost('/api/v1/devices/' + deviceId + '/commands', cmd)
      .then((txt: string) => AgentClient.parseToolResult(txt))
    return AgentClient.commandWithTimeout(raw, COMMAND_TIMEOUT_MS, requestId)
  }

  // ---- set_control_mode（契约 §11 / §15.3）----
  static setControlMode(deviceId: string, mode: string): Promise<ToolResult> {
    const requestId: string = AgentClient.genRequestId()
    if (AgentClient.demo) {
      return DemoAgent.get().setControlMode(deviceId, mode, requestId)
    }
    const args: SetControlModeArgs = { mode: mode }
    const cmdBody: CommandBody = {
      schema_version: '0.1-rc1',
      type: 'command',
      request_id: requestId,
      device_id: deviceId,
      command: 'set_control_mode',
      args: args
    }
    const cmd: string = JSON.stringify(cmdBody)
    const raw: Promise<ToolResult> = AgentClient.httpPost('/api/v1/devices/' + deviceId + '/commands', cmd)
      .then((txt: string) => AgentClient.parseToolResult(txt))
    return AgentClient.commandWithTimeout(raw, COMMAND_TIMEOUT_MS, requestId)
  }

  // ---- 自治执行授权确认 ----
  static confirmAutonomy(requestId: string, approved: boolean): Promise<boolean> {
    if (AgentClient.demo) {
      return DemoAgent.get().confirmAutonomy(requestId, approved)
    }
    const bodyObj: AutonomyConfirmBody = { request_id: requestId, approved: approved }
    const body: string = JSON.stringify(bodyObj)
    return AgentClient.httpPost('/api/v1/autonomy/confirm', body).then(() => true)
  }

  // ---- 事件推送订阅（SSE；Agent API 不可达时静默降级，由轮询兜底）----
  // SSE 是长连接，断线（dataEnd/异常）后按 1s/2s/4s/… 有界退避自动重连。
  static subscribeEvents(deviceId: string, cb: (msg: PushMessage) => void): void {
    AgentClient.uiCallback = cb
    if (AgentClient.demo) {
      DemoAgent.get().subscribe(cb)
      return
    }
    // generation 递增使旧连接的异步回调失效，避免退避重连与手动切换竞态。
    AgentClient.sseGeneration = AgentClient.sseGeneration + 1
    const generation: number = AgentClient.sseGeneration
    AgentClient.sseReconnectAttempt = 0
    AgentClient.openSse(deviceId, generation)
  }

  // 打开一次 SSE 连接；断线时由 scheduleSseReconnect 重建。
  private static openSse(deviceId: string, generation: number): void {
    if (generation !== AgentClient.sseGeneration) {
      return // 已被更新订阅或退订取代
    }
    try {
      const req = http.createHttp()
      AgentClient.sseRequest = req
      AgentClient.sseBuffer = ''
      req.on('dataReceive', (data: ArrayBuffer) => {
        if (generation !== AgentClient.sseGeneration) {
          return
        }
        const bytes: Uint8Array = new Uint8Array(data)
        let chunk: string = ''
        for (let i = 0; i < bytes.length; i++) {
          chunk = chunk + String.fromCharCode(bytes[i])
        }
        AgentClient.sseBuffer = AgentClient.sseBuffer + chunk
        AgentClient.drainSse(deviceId)
      })
      req.on('dataEnd', () => {
        if (generation !== AgentClient.sseGeneration) {
          return
        }
        AgentClient.sseBuffer = ''
        AgentClient.scheduleSseReconnect(deviceId, generation)
      })
      const options: http.HttpRequestOptions = {
        method: http.RequestMethod.GET,
        header: { 'Accept': 'text/event-stream', 'Cache-Control': 'no-cache' },
        connectTimeout: 5000,
        readTimeout: 60000
      }
      req.request(AgentClient.base + '/api/v1/devices/' + deviceId + '/events', options)
        .then((resp: http.HttpResponse) => {
          if (generation !== AgentClient.sseGeneration) {
            return
          }
          if (resp.responseCode !== 200) {
            console.warn('[agent-ui] SSE subscribe failed: HTTP ' + resp.responseCode.toString())
            AgentClient.scheduleSseReconnect(deviceId, generation)
          }
        })
        .catch((e: Error) => {
          if (generation !== AgentClient.sseGeneration) {
            return
          }
          console.warn('[agent-ui] SSE subscribe unavailable, polling covers: ' + e.message)
          AgentClient.scheduleSseReconnect(deviceId, generation)
        })
    } catch (e) {
      if (generation !== AgentClient.sseGeneration) {
        return
      }
      console.warn('[agent-ui] SSE subscribe unavailable, polling covers: ' + (e as Error).message)
      AgentClient.scheduleSseReconnect(deviceId, generation)
    }
  }

  // 有界指数退避重连：1s → 2s → 4s → 8s → 上限 10s。
  private static scheduleSseReconnect(deviceId: string, generation: number): void {
    if (generation !== AgentClient.sseGeneration) {
      return
    }
    if (AgentClient.sseReconnectTimer !== -1) {
      clearTimeout(AgentClient.sseReconnectTimer)
    }
    const attempt: number = AgentClient.sseReconnectAttempt
    AgentClient.sseReconnectAttempt = attempt + 1
    const delayMs: number = Math.min(1000 * Math.pow(2, attempt), 10000)
    AgentClient.sseReconnectTimer = setTimeout(() => {
      AgentClient.sseReconnectTimer = -1
      AgentClient.openSse(deviceId, generation)
    }, delayMs)
  }

  // 解析 SSE 缓冲中的完整帧（event:/data: 行，空行分隔）。
  private static drainSse(deviceId: string): void {
    while (true) {
      const frameEnd: number = AgentClient.sseBuffer.indexOf('\n\n')
      if (frameEnd < 0) {
        return
      }
      const frame: string = AgentClient.sseBuffer.substring(0, frameEnd)
      AgentClient.sseBuffer = AgentClient.sseBuffer.substring(frameEnd + 2)
      let dataLine: string = ''
      for (const line of frame.split('\n')) {
        if (line.startsWith('data: ')) {
          dataLine = line.substring(6)
          break
        }
      }
      if (dataLine.length === 0) {
        continue // 心跳注释或空帧
      }
      if (AgentClient.uiCallback !== null) {
        try {
          AgentClient.uiCallback(AgentClient.parsePush(dataLine))
        } catch (e) {
          console.warn('[agent-ui] push parse failed: ' + (e as Error).message)
        }
      }
    }
  }

  static unsubscribeEvents(): void {
    // demo 模式：用同一回调引用从 DemoAgent 移除（防止切换模式时 listener 累积）
    if (AgentClient.uiCallback !== null) {
      DemoAgent.get().unsubscribe(AgentClient.uiCallback)
      AgentClient.uiCallback = null
    }
    if (AgentClient.demo) {
      return
    }
    // 递增代数使所有待执行的重连/回调失效。
    AgentClient.sseGeneration = AgentClient.sseGeneration + 1
    if (AgentClient.sseReconnectTimer !== -1) {
      clearTimeout(AgentClient.sseReconnectTimer)
      AgentClient.sseReconnectTimer = -1
    }
    AgentClient.sseReconnectAttempt = 0
    if (AgentClient.sseRequest !== null) {
      try {
        AgentClient.sseRequest.destroy()
      } catch (e) {
        // 忽略关闭异常
      }
      AgentClient.sseRequest = null
    }
    AgentClient.sseBuffer = ''
  }

  // ---- 解析 ----
  static parseToolResult(txt: string): ToolResult {
    const raw = JSON.parse(txt) as ToolResult
    const err: ToolError | null = raw.error !== undefined && raw.error !== null
      ? { code: raw.error.code, message: raw.error.message }
      : null
    const r: ToolResult = {
      request_id: raw.request_id,
      status: raw.status,
      result: raw.result !== undefined && raw.result !== null ? raw.result : null,
      error: err
    }
    return r
  }

  static parsePush(txt: string): PushMessage {
    const raw = JSON.parse(txt) as PushMessage
    let name: string = ''
    if (typeof raw.name === 'string' && raw.name.length > 0) {
      name = raw.name
    }
    let data: ChangeData | null = null
    if (raw.data !== undefined && raw.data !== null && raw.data.to !== undefined) {
      data = { from: raw.data.from, to: raw.data.to }
    }
    if (name.length > 0) {
      return { kind: 'event', name: name, data: data, request_id: raw.request_id, description: raw.description }
    }
    // autonomy_request
    return {
      kind: 'autonomy_request',
      name: '',
      data: null,
      request_id: raw.request_id,
      description: raw.description
    }
  }

  // ---- HTTP ----
  static httpGet(path: string): Promise<string> {
    const req = http.createHttp()
    return new Promise<string>((resolve: (v: string) => void, reject: (e: Error) => void) => {
      const options: http.HttpRequestOptions = {
        method: http.RequestMethod.GET,
        connectTimeout: 5000,
        readTimeout: 8000
      }
      req.request(AgentClient.base + path, options)
        .then((resp: http.HttpResponse) => {
          if (resp.responseCode === 200) {
            resolve(resp.result as string)
          } else {
            const detail: string = typeof resp.result === 'string' && resp.result.length > 0
              ? resp.result
              : 'HTTP ' + resp.responseCode.toString()
            reject(new Error(detail))
          }
        })
        .catch((e: Error) => {
          reject(e)
        })
        .finally(() => {
          req.destroy()
        })
    })
  }

  static httpPost(path: string, body: string): Promise<string> {
    const req = http.createHttp()
    return new Promise<string>((resolve: (v: string) => void, reject: (e: Error) => void) => {
      const options: http.HttpRequestOptions = {
        method: http.RequestMethod.POST,
        header: { 'Content-Type': 'application/json' },
        extraData: body,
        connectTimeout: 5000,
        readTimeout: 10000
      }
      req.request(AgentClient.base + path, options)
        .then((resp: http.HttpResponse) => {
          if (resp.responseCode === 200) {
            resolve(resp.result as string)
          } else {
            const detail: string = typeof resp.result === 'string' && resp.result.length > 0
              ? resp.result
              : 'HTTP ' + resp.responseCode.toString()
            reject(new Error(detail))
          }
        })
        .catch((e: Error) => {
          reject(e)
        })
        .finally(() => {
          req.destroy()
        })
    })
  }

  // ---- 命令 5s 超时 → UNKNOWN（契约 §13.1 / §14.2），不推断成败 ----
  static commandWithTimeout(p: Promise<ToolResult>, ms: number, requestId: string): Promise<ToolResult> {
    return new Promise<ToolResult>((resolve: (r: ToolResult) => void) => {
      let settled: boolean = false
      const timer: number = setTimeout(() => {
        if (!settled) {
          settled = true
          const err: ToolError = { code: 'RESULT_TIMEOUT', message: 'No command_result received within 5 seconds' }
          const r: ToolResult = {
            request_id: requestId,
            status: 'UNKNOWN',
            result: null,
            error: err
          }
          resolve(r)
        }
      }, ms)
      p.then((r: ToolResult) => {
        if (!settled) {
          settled = true
          clearTimeout(timer)
          resolve(r)
        }
      }).catch((e: Error) => {
        if (!settled) {
          settled = true
          clearTimeout(timer)
          const err: ToolError = { code: 'HTTP_ERROR', message: e.message }
          const r: ToolResult = {
            request_id: requestId,
            status: 'FAILED',
            result: null,
            error: err
          }
          resolve(r)
        }
      })
    })
  }

  static genRequestId(): string {
    return 'ui-' + new Date().getTime().toString() + '-' + Math.floor(Math.random() * 100000).toString()
  }
}

// ---------------------------------------------------------------------------
// 授权弹窗（自治执行前用户确认，CustomDialog）
// ---------------------------------------------------------------------------
@CustomDialog
struct AuthDialog {
  controller: CustomDialogController
  req: AuthRequest = new AuthRequest()
  onConfirm: () => void = () => {}
  onCancel: () => void = () => {}

  build() {
    Column() {
      Text(this.req.title)
        .fontSize(18)
        .fontWeight(FontWeight.Bold)
        .fontColor('#1a1a1a')
      Text(this.req.message)
        .fontSize(14)
        .fontColor('#666666')
        .lineHeight(20)
        .margin({ top: 12 })
      if (this.req.requestId.length > 0) {
        Text('request_id: ' + this.req.requestId)
          .fontSize(10)
          .fontColor('#999999')
          .margin({ top: 8 })
      }
      Row({ space: 16 }) {
        Button('取消')
          .fontSize(14)
          .backgroundColor('#eef0f3')
          .fontColor('#666666')
          .layoutWeight(1)
          .onClick(() => {
            this.controller.close()
            this.onCancel()
          })
        Button('确认执行')
          .fontSize(14)
          .backgroundColor('#e64545')
          .fontColor(Color.White)
          .layoutWeight(1)
          .onClick(() => {
            this.controller.close()
            this.onConfirm()
          })
      }
      .width('100%')
      .margin({ top: 20 })
    }
    .padding(24)
    .width('85%')
    .backgroundColor(Color.White)
    .borderRadius(16)
  }
}

// ---------------------------------------------------------------------------
// 主页面
// ---------------------------------------------------------------------------
@Entry
@Component
struct Index {
  // ---------- 状态（@State，驱动 UI）----------
  @State deviceName: string = DEVICE_ID
  @State availability: string = STATUS_UNKNOWN   // ONLINE / STALE / OFFLINE / UNKNOWN
  @State lastUpdateText: string = '--:--:--'
  @State apiError: boolean = false
  @State demoMode: boolean = false

  @State motionDetected: boolean = false
  @State isBright: boolean = true

  @State lightOn: boolean = false
  @State lightCmdState: string = 'IDLE'          // IDLE | SENDING | SUCCESS | FAILED | UNKNOWN
  @State lightCmdMsg: string = ''

  @State controlMode: string = 'AUTO'
  @State modeCmdState: string = 'IDLE'           // IDLE | SENDING | SUCCESS | FAILED
  @State modeCmdMsg: string = ''

  @State logs: EventLogItem[] = []

  // 收到事件时卡片闪烁
  @State flashMotion: boolean = false
  @State flashBright: boolean = false
  @State flashLight: boolean = false

  // ---------- 非响应式内部状态 ----------
  private pollTimer: number = -1
  private flashTimers: number[] = []
  private refreshing: boolean = false
  private authRequest: AuthRequest = new AuthRequest()
  // UNKNOWN 命令的目标值：回读确认时用于判断是否达到目标（契约 §13.1/§14.3，不臆断成败）
  private pendingLightTarget: boolean | null = null
  private pendingModeTarget: string | null = null

  authDialogCtrl: CustomDialogController = new CustomDialogController({
    builder: AuthDialog({
      req: this.authRequest,
      onConfirm: (): void => {
        this.confirmAutonomous()
      },
      onCancel: (): void => {
        this.cancelAutonomous()
      }
    }),
    alignment: DialogAlignment.Center,
    autoCancel: false,
    customStyle: false
  })

  // ---------- 生命周期 ----------
  aboutToAppear(): void {
    AgentClient.configure(AGENT_API_BASE, this.demoMode)
    this.refresh()                                        // 页面加载：获取初始状态
    this.pollTimer = setInterval(() => { this.refresh() }, POLL_INTERVAL_MS) // 每 3 秒轮询
    AgentClient.subscribeEvents(DEVICE_ID, (msg: PushMessage) => { this.onPush(msg) }) // 事件推送
    this.addLog('SYSTEM', '页面已加载，开始轮询（3s）并订阅事件')
  }

  aboutToDisappear(): void {
    if (this.pollTimer !== -1) {
      clearInterval(this.pollTimer)
      this.pollTimer = -1
    }
    for (const t of this.flashTimers) {
      clearTimeout(t)
    }
    this.flashTimers = []
    AgentClient.unsubscribeEvents()
    try {
      this.authDialogCtrl.close()
    } catch (e) {
      // 弹窗可能未打开，close 失败可忽略
    }
  }

  // ---------- 数据流：轮询 / 事件推送 → 应用快照 ----------
  private async refresh(): Promise<void> {
    if (this.refreshing) {
      return
    }
    this.refreshing = true
    try {
      const snap: Snapshot = await AgentClient.getSnapshot(DEVICE_ID)
      this.applySnapshot(snap)
      this.apiError = false
    } catch (e) {
      this.apiError = true
      this.addLog('SYSTEM', '获取状态失败：' + (e as Error).message)
    } finally {
      this.refreshing = false
    }
  }

  private applySnapshot(snap: Snapshot): void {
    const dev = snap.device
    const gw = snap.gateway
    this.deviceName = dev.device_id
    this.availability = gw.availability
    this.motionDetected = dev.sensors.motion_detected
    this.isBright = dev.sensors.is_bright
    this.controlMode = dev.control_mode
    this.lightOn = dev.actuators.light.reported.power === 'ON'
    this.lastUpdateText = this.formatNow()
    // UNKNOWN 命令：回读确认（契约 §14.3）——必须与命令目标比对，不臆断成功。
    // 灯控制：
    if (this.lightCmdState === 'UNKNOWN' && this.pendingLightTarget !== null) {
      if (this.lightOn === this.pendingLightTarget) {
        this.lightCmdState = 'SUCCESS'
        this.lightCmdMsg = '已回读确认'
        this.addLog('SYSTEM', '回读确认：灯' + (this.lightOn ? '开' : '关') + '（达到目标）')
      } else {
        this.lightCmdState = 'FAILED'
        this.lightCmdMsg = '回读未达目标'
        // lightOn 已由上方的快照赋值覆盖为真实状态，即视为回滚乐观更新
        this.addLog('SYSTEM', '回读未达目标：灯实际' + (this.lightOn ? '开' : '关'))
      }
      this.pendingLightTarget = null
    }
    // 模式切换：
    if (this.modeCmdState === 'UNKNOWN' && this.pendingModeTarget !== null) {
      if (this.controlMode === this.pendingModeTarget) {
        this.modeCmdState = 'SUCCESS'
        this.modeCmdMsg = '已回读确认'
        this.addLog('SYSTEM', '模式回读确认：' + this.controlMode)
      } else {
        this.modeCmdState = 'FAILED'
        this.modeCmdMsg = '回读未达目标'
        this.addLog('SYSTEM', '模式回读未达目标：实际 ' + this.controlMode)
      }
      this.pendingModeTarget = null
    }
  }

  // ---------- 事件推送处理 ----------
  private onPush(msg: PushMessage): void {
    if (msg.kind === 'event') {
      this.onDeviceEvent(msg)
    } else {
      this.onAutonomyRequest(msg)
    }
  }

  private onDeviceEvent(msg: PushMessage): void {
    const name: string = msg.name
    const to = msg.data !== null ? msg.data.to : null
    if (name === 'motion_changed') {
      this.motionDetected = to === true
      this.flash('motion')
      this.addLog('EVENT', 'motion_changed：' + (to === true ? '有人' : '无人'))
    } else if (name === 'brightness_changed') {
      this.isBright = to === true
      this.flash('bright')
      this.addLog('EVENT', 'brightness_changed：' + (to === true ? '明亮' : '昏暗'))
    } else if (name === 'light_reported_changed') {
      this.lightOn = to === 'ON'
      this.flash('light')
      this.addLog('EVENT', 'light_reported_changed：灯' + (to === 'ON' ? '开' : '关'))
    } else if (name === 'control_mode_changed') {
      this.controlMode = to === 'AUTO' ? 'AUTO' : 'REMOTE'
      this.addLog('EVENT', 'control_mode_changed：' + this.controlMode)
    } else {
      this.addLog('EVENT', name + '：' + this.strOf(to))
    }
  }

  private onAutonomyRequest(msg: PushMessage): void {
    this.authRequest.title = '自治执行确认'
    this.authRequest.message = msg.description.length > 0
      ? msg.description
      : 'Agent 提议执行自治动作，请确认。'
    this.authRequest.requestId = msg.request_id
    this.addLog('AUTH', '收到自治执行请求')
    this.authDialogCtrl.open()
  }

  private confirmAutonomous(): void {
    const rid: string = this.authRequest.requestId
    this.addLog('AUTH', '已授权执行：' + rid)
    AgentClient.confirmAutonomy(rid, true)
      .then(() => { this.refresh() })
      .catch((e: Error) => {
        // Agent HTTP API 在正式自治链未建立时返回 501；如实提示，不伪装成功。
        const msg: string = e.message.indexOf('501') >= 0
          ? '正式自治链未建立，授权确认暂不可用'
          : e.message
        this.addLog('AUTH', '授权上报失败：' + msg)
        promptAction.showToast({ message: msg, duration: 2500 })
      })
  }

  private cancelAutonomous(): void {
    const rid: string = this.authRequest.requestId
    this.addLog('AUTH', '已拒绝自治执行：' + rid)
    AgentClient.confirmAutonomy(rid, false).catch((e: Error) => {
      const msg: string = e.message.indexOf('501') >= 0
        ? '正式自治链未建立，授权确认暂不可用'
        : e.message
      this.addLog('AUTH', '拒绝上报失败：' + msg)
    })
  }

  // ---------- 用户操作：开灯（乐观更新状态机）----------
  private toggleLight(target: boolean): void {
    if (!this.canOperate()) {
      return
    }
    if (this.lightCmdState === 'SENDING') {
      return // 防重入
    }
    const previous: boolean = this.lightOn
    this.lightOn = target // 乐观更新
    this.pendingLightTarget = target // 记录目标，供 UNKNOWN 回读确认比对
    this.lightCmdState = 'SENDING'
    this.lightCmdMsg = '执行中…'
    this.addLog('CMD', 'set_light(' + (target ? 'ON' : 'OFF') + ') 发送中')
    AgentClient.setLight(DEVICE_ID, target ? 'ON' : 'OFF')
      .then((res: ToolResult) => {
        this.handleLightResult(res, target, previous)
      })
  }

  private handleLightResult(res: ToolResult, target: boolean, previous: boolean): void {
    if (res.status === 'SUCCESS') {
      this.lightCmdState = 'SUCCESS'
      this.lightCmdMsg = '已执行'
      this.pendingLightTarget = null
      this.addLog('CMD', 'set_light → SUCCESS')
      this.refresh() // 回读验证（软件层 E1）
    } else if (res.status === 'FAILED') {
      this.lightCmdState = 'FAILED'
      this.lightOn = previous // 失败回滚
      this.pendingLightTarget = null
      const code: string = res.error !== null ? res.error.code : 'UNKNOWN_ERROR'
      this.lightCmdMsg = '失败：' + code
      this.addLog('CMD', 'set_light → FAILED ' + code)
      if (code === 'MODE_CONFLICT') {
        promptAction.showToast({ message: 'AUTO 模式下无法手动控灯，请先切换 REMOTE', duration: 2500 })
      } else {
        promptAction.showToast({ message: '灯控制失败：' + code, duration: 2000 })
      }
    } else {
      // UNKNOWN：不推断成败，保持乐观值并标记未知，等待回读（契约 §13.1）
      this.lightCmdState = 'UNKNOWN'
      this.lightCmdMsg = '结果未知，回读确认中…'
      this.addLog('CMD', 'set_light → UNKNOWN（RESULT_TIMEOUT），回读确认')
      this.refresh()
    }
  }

  // ---------- 用户操作：模式切换（确认对话框）----------
  private requestModeSwitch(mode: string): void {
    if (mode === this.controlMode) {
      return
    }
    if (!this.canOperate()) {
      return
    }
    if (this.modeCmdState === 'SENDING') {
      return
    }
    const hint: string = mode === 'AUTO'
      ? '切换后立即按本地 AUTO 规则重算灯状态。'
      : '切换后灯保持当前状态，等待手动控制。'
    AlertDialog.show({
      title: '切换控制模式',
      message: '确定将控制模式从 ' + this.controlMode + ' 切换为 ' + mode + ' 吗？' + hint,
      primaryButton: {
        value: '取消',
        action: () => {}
      },
      secondaryButton: {
        value: '确认切换',
        action: () => { this.sendModeSwitch(mode) }
      },
      cancel: () => {}
    })
  }

  private sendModeSwitch(mode: string): void {
    this.modeCmdState = 'SENDING'
    this.modeCmdMsg = '执行中…'
    this.pendingModeTarget = mode // 记录目标，供 UNKNOWN 回读确认比对
    this.addLog('CMD', 'set_control_mode(' + mode + ') 发送中')
    AgentClient.setControlMode(DEVICE_ID, mode)
      .then((res: ToolResult) => {
        if (res.status === 'SUCCESS') {
          this.modeCmdState = 'SUCCESS'
          this.modeCmdMsg = '已切换'
          this.controlMode = mode
          this.pendingModeTarget = null
          this.addLog('CMD', 'set_control_mode → SUCCESS')
          this.refresh()
        } else if (res.status === 'FAILED') {
          this.modeCmdState = 'FAILED'
          this.pendingModeTarget = null
          const code: string = res.error !== null ? res.error.code : 'UNKNOWN_ERROR'
          this.modeCmdMsg = '失败：' + code
          this.addLog('CMD', 'set_control_mode → FAILED ' + code)
          promptAction.showToast({ message: '模式切换失败：' + code, duration: 2000 })
        } else {
          this.modeCmdState = 'UNKNOWN'
          this.modeCmdMsg = '结果未知，回读确认中…'
          this.addLog('CMD', 'set_control_mode → UNKNOWN，回读确认')
          this.refresh()
        }
      })
  }

  // ---------- 操作前置检查：STALE/OFFLINE 禁止控制（契约 §5）----------
  private canOperate(): boolean {
    if (this.availability === STATUS_OFFLINE) {
      promptAction.showToast({ message: '设备离线，无法执行操作', duration: 2000 })
      return false
    }
    if (this.availability === STATUS_STALE) {
      promptAction.showToast({ message: '状态陈旧，无法确认当前事实，禁止控制', duration: 2000 })
      return false
    }
    if (this.apiError) {
      promptAction.showToast({ message: '无法连接 Agent，操作暂不可用', duration: 2000 })
      return false
    }
    return true
  }

  // ---------- 事件卡片闪烁 ----------
  private flash(kind: string): void {
    this.setFlash(kind, true)
    const t1: number = setTimeout(() => { this.setFlash(kind, false) }, 350)
    const t2: number = setTimeout(() => { this.setFlash(kind, true) }, 700)
    const t3: number = setTimeout(() => { this.setFlash(kind, false) }, 1050)
    this.flashTimers.push(t1)
    this.flashTimers.push(t2)
    this.flashTimers.push(t3)
  }

  private setFlash(kind: string, on: boolean): void {
    if (kind === 'motion') {
      this.flashMotion = on
    } else if (kind === 'bright') {
      this.flashBright = on
    } else if (kind === 'light') {
      this.flashLight = on
    }
  }

  // ---------- 日志 ----------
  private addLog(kind: string, content: string): void {
    const item: EventLogItem = { time: this.formatNow(), kind: kind, content: content }
    const next: EventLogItem[] = [item].concat(this.logs)
    this.logs = next.length > MAX_LOG_ITEMS ? next.slice(0, MAX_LOG_ITEMS) : next
  }

  // ---------- 工具 ----------
  private formatNow(): string {
    const d = new Date()
    return this.pad(d.getHours()) + ':' + this.pad(d.getMinutes()) + ':' + this.pad(d.getSeconds())
  }

  private pad(n: number): string {
    return n < 10 ? '0' + n.toString() : n.toString()
  }

  private strOf(v: boolean | string | null): string {
    if (v === null) {
      return '-'
    }
    if (typeof v === 'boolean') {
      return v ? 'true' : 'false'
    }
    return v
  }

  private statusText(): string {
    if (this.availability === STATUS_ONLINE) {
      return '在线'
    }
    if (this.availability === STATUS_STALE) {
      return '陈旧'
    }
    if (this.availability === STATUS_OFFLINE) {
      return '离线'
    }
    return '未知'
  }

  private statusColor(): string {
    if (this.availability === STATUS_ONLINE) {
      return '#18a058' // 绿
    }
    if (this.availability === STATUS_STALE) {
      return '#f0a020' // 黄
    }
    if (this.availability === STATUS_OFFLINE) {
      return '#e64545' // 红
    }
    return '#999999' // 灰
  }

  // -------------------------------------------------------------------------
  // UI 构建
  // -------------------------------------------------------------------------
  build() {
    Column() {
      Scroll() {
        Column({ space: 12 }) {
          // 1. 顶部状态栏：设备名 + 在线指示器 + 最后更新时间
          this.HeaderBar()

          // 6. 错误提示横幅：离线红色 / 陈旧黄色
          if (this.apiError || this.availability === STATUS_OFFLINE) {
            Row() {
              Text('设备离线 / 无法连接 Agent —— 控制操作不可用')
                .fontSize(13)
                .fontColor(Color.White)
            }
            .width('100%')
            .padding({ top: 8, bottom: 8, left: 12, right: 12 })
            .backgroundColor('#e64545')
            .borderRadius(8)
          } else if (this.availability === STATUS_STALE) {
            Row() {
              Text('状态陈旧（超过 ' + (STALE_AGE_MS / 1000).toString() + ' 秒未更新）—— 控制操作受限')
                .fontSize(13)
                .fontColor('#5c3d00')
            }
            .width('100%')
            .padding({ top: 8, bottom: 8, left: 12, right: 12 })
            .backgroundColor('#ffe9a8')
            .borderRadius(8)
          }

          // 演示模式切换 + 演示操作（明确标注，不代表实体闭环）
          Row() {
            Text('演示模式').fontSize(12).fontColor('#8a63d2')
            Blank()
            Toggle({ type: ToggleType.Switch, isOn: this.demoMode })
              .selectedColor('#8a63d2')
              .onChange((on: boolean) => {
                this.demoMode = on
                AgentClient.configure(AGENT_API_BASE, on)
                // 切换事件源：演示模式 → DemoAgent；真实模式 → Agent API SSE
                AgentClient.unsubscribeEvents()
                AgentClient.subscribeEvents(DEVICE_ID, (msg: PushMessage) => { this.onPush(msg) })
                this.addLog('SYSTEM', on ? '已切换到演示模式（本地模拟，不代表实体闭环）' : '已切换到真实 Agent 接口')
              })
          }
          .width('100%')
          .padding({ left: 12, right: 12 })
          if (this.demoMode) {
            Row() {
              Text('演示模式：数据为本地模拟，不代表实体闭环').fontSize(11).fontColor('#8a63d2')
              Blank()
              Button('模拟事件')
                .fontSize(12)
                .height(28)
                .backgroundColor('#8a63d2')
                .onClick(() => { DemoAgent.get().simulateMotionEvent() })
              Button('模拟自治请求')
                .fontSize(12)
                .height(28)
                .backgroundColor('#e64545')
                .margin({ left: 8 })
                .onClick(() => { DemoAgent.get().simulateAutonomyRequest() })
            }
            .width('100%')
          }

          // 2. 传感器卡片：PIR 有人/无人 + 明暗 明亮/昏暗
          Row({ space: 12 }) {
            this.SensorCard('PIR 人体', this.motionDetected ? '有人' : '无人',
              this.motionDetected ? '#e64545' : '#999999', this.flashMotion)
            this.SensorCard('环境明暗', this.isBright ? '明亮' : '昏暗',
              this.isBright ? '#18a058' : '#5a5a5a', this.flashBright)
          }
          .width('100%')

          // 3. 控制卡片：灯开关 + 模式切换
          this.ControlCard()

          // 执行中指示
          if (this.lightCmdState === 'SENDING' || this.modeCmdState === 'SENDING') {
            Row({ space: 8 }) {
              LoadingProgress()
                .width(18)
                .height(18)
                .color('#0a59f7')
              Text('执行中…')
                .fontSize(13)
                .fontColor('#0a59f7')
            }
            .width('100%')
            .justifyContent(FlexAlign.Center)
            .padding(6)
          }

          // 4. 事件日志：最近 10 条 [时间][类型][内容]
          this.LogCard()

          // 诚实性声明（ARCHITECTURE.md：界面状态必须来自真实回读）
          Text('状态来自 Agent 回读；命令受理 ≠ 实体闭环验证')
            .fontSize(10)
            .fontColor('#bbbbbb')
            .width('100%')
            .textAlign(TextAlign.Center)
            .margin({ bottom: 12 })
        }
        .width('100%')
        .padding(12)
      }
      .width('100%')
      .height('100%')
      .scrollBar(BarState.Off)
    }
    .width('100%')
    .height('100%')
    .backgroundColor('#f2f3f5')
  }

  // ---------- 子组件 ----------
  @Builder
  HeaderBar() {
    Row() {
      Column() {
        Text(this.deviceName)
          .fontSize(18)
          .fontWeight(FontWeight.Bold)
          .fontColor('#1a1a1a')
        Row({ space: 6 }) {
          Circle()
            .width(10)
            .height(10)
            .fill(this.statusColor())
          Text(this.statusText())
            .fontSize(13)
            .fontColor(this.statusColor())
        }
        .margin({ top: 4 })
      }
      .alignItems(HorizontalAlign.Start)

      Blank()

      Column() {
        Text('最后更新')
          .fontSize(11)
          .fontColor('#999999')
        Text(this.lastUpdateText)
          .fontSize(14)
          .fontWeight(FontWeight.Medium)
          .fontColor('#333333')
          .margin({ top: 2 })
      }
      .alignItems(HorizontalAlign.End)
    }
    .width('100%')
    .padding(16)
    .backgroundColor(Color.White)
    .borderRadius(12)
  }

  @Builder
  SensorCard(title: string, value: string, color: string, flash: boolean) {
    Column() {
      Text(title)
        .fontSize(12)
        .fontColor('#999999')
      Text(value)
        .fontSize(22)
        .fontWeight(FontWeight.Bold)
        .fontColor(color)
        .margin({ top: 8 })
    }
    .layoutWeight(1)
    .padding(16)
    .alignItems(HorizontalAlign.Start)
    .backgroundColor(flash ? '#fff3cd' : Color.White)
    .borderRadius(12)
    .animation({ duration: 200, curve: Curve.EaseOut })
  }

  @Builder
  ControlCard() {
    Column() {
      Row() {
        Text('灯')
          .fontSize(16)
          .fontWeight(FontWeight.Medium)
          .fontColor('#1a1a1a')
        Blank()
        Text(this.lightCmdMsg)
          .fontSize(12)
          .fontColor(this.lightCmdState === 'FAILED' || this.lightCmdState === 'UNKNOWN' ? '#e64545' : '#999999')
        Toggle({ type: ToggleType.Switch, isOn: this.lightOn })
          .selectedColor('#0a59f7')
          .enabled(this.lightCmdState !== 'SENDING')
          .onChange((isOn: boolean) => { this.toggleLight(isOn) })
      }
      .width('100%')

      Divider()
        .strokeWidth(1)
        .color('#f0f0f0')
        .margin({ top: 12, bottom: 12 })

      Row() {
        Text('控制模式')
          .fontSize(16)
          .fontWeight(FontWeight.Medium)
          .fontColor('#1a1a1a')
        Blank()
        Text(this.modeCmdMsg)
          .fontSize(12)
          .fontColor(this.modeCmdState === 'FAILED' || this.modeCmdState === 'UNKNOWN' ? '#e64545' : '#999999')
          .margin({ right: 10 })
        this.ModeSegment()
      }
      .width('100%')
    }
    .width('100%')
    .padding(16)
    .backgroundColor(Color.White)
    .borderRadius(12)
  }

  @Builder
  ModeSegment() {
    Row() {
      this.ModeButton('AUTO')
      this.ModeButton('REMOTE')
    }
    .padding(3)
    .backgroundColor('#eef0f3')
    .borderRadius(8)
  }

  @Builder
  ModeButton(m: string) {
    Text(m)
      .fontSize(13)
      .fontWeight(this.controlMode === m ? FontWeight.Medium : FontWeight.Normal)
      .fontColor(this.controlMode === m ? Color.White : '#666666')
      .padding({ left: 18, right: 18, top: 6, bottom: 6 })
      .backgroundColor(this.controlMode === m ? '#0a59f7' : Color.Transparent)
      .borderRadius(6)
      .onClick(() => { this.requestModeSwitch(m) })
  }

  @Builder
  LogCard() {
    Column() {
      Text('事件日志（最近 ' + MAX_LOG_ITEMS.toString() + ' 条）')
        .fontSize(16)
        .fontWeight(FontWeight.Medium)
        .fontColor('#1a1a1a')
        .margin({ bottom: 8 })

      if (this.logs.length === 0) {
        Text('暂无事件记录')
          .fontSize(12)
          .fontColor('#cccccc')
          .width('100%')
          .textAlign(TextAlign.Center)
          .padding({ top: 16, bottom: 16 })
      } else {
        ForEach(this.logs, (item: EventLogItem) => {
          Row() {
            Text(item.time)
              .fontSize(11)
              .fontColor('#999999')
              .width(64)
            Text(item.kind)
              .fontSize(11)
              .fontColor('#0a59f7')
              .width(80)
            Text(item.content)
              .fontSize(12)
              .fontColor('#333333')
              .layoutWeight(1)
              .maxLines(1)
              .textOverflow({ overflow: TextOverflow.Ellipsis })
          }
          .width('100%')
          .padding({ top: 5, bottom: 5 })
        }, (item: EventLogItem, index: number) => item.time + '-' + item.kind + '-' + index.toString())
      }
    }
    .width('100%')
    .padding(16)
    .backgroundColor(Color.White)
    .borderRadius(12)
  }
}
