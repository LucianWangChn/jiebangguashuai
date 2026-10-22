// index.ets —— OpenHarmony 人机交互主页面（Product Agent 控制台）
//
// 正式产品链路固定为：OpenHarmony ↔ Product Agent ↔ Gateway ↔ IoTDA/设备。
// 本页面只实现 book/contracts/openharmony-agent-service-contract.md v0.1-draft1：
//   POST /api/v1/requests
//   POST /api/v1/authorizations
//   GET  /api/v1/tasks?request_id=...
//   GET  /api/v1/snapshot?device_id=...
// MVP 不使用事件长连接，任务与异构快照均通过轮询恢复。Harmony 不持有 Gateway
// 地址、Gateway Token、IoTDA/MQTT 凭据，也不构造 Device Command JSON。
//
// 快照按 Product Agent envelope 的 profile/schema_version 分流：
//   lighting / 0.1-rc1
//   environment / 0.2-env-draft1
// STALE/OFFLINE 数据不作为当前事实；服务返回不确定结果时只查询同一 request_id，
// 绝不自动创建替代请求。
//
// 部署层必须在页面加载前通过 AppStorage 注入 Product Agent 地址和 Agent API Token，
// 键名见 AgentDeployment。源码没有电脑环回地址默认值，也没有任何 Gateway 配置。
// 演示模式仅为本地模拟，界面明确标注，不代表实体闭环。

import http from '@ohos.net.http'
import promptAction from '@ohos.promptAction'
import mediaquery from '@ohos.mediaquery'
import { common } from '@kit.AbilityKit'
import { CallbackVoiceStateSink, DelegatingVoiceCommandDispatcher, VoiceController, VoiceState } from '../voice/VoiceController'
import { RelayCommandRecognizer, RelayVoiceSession, RelayWakeWordDetector } from '../voice/RelayVoiceSession'
import { VoiceDeployment, VoiceDeploymentConfig } from '../voice/VoiceDeployment'
import { ServicePanel } from '../services/ServicePanel'

const POLL_INTERVAL_MS: number = 3000
// 12 次 × 3 秒 ≈ 36 秒：足够等到真终态，又不会让入口永久卡住。
const MAX_TASK_RECOVERY_ATTEMPTS: number = 12
const TASK_POLL_INTERVAL_MS: number = 800
const TASK_POLL_LIMIT: number = 20
const STALE_AGE_MS: number = 15000
const MAX_LOG_ITEMS: number = 10

const STATUS_ONLINE: string = 'ONLINE'
const STATUS_STALE: string = 'STALE'
const STATUS_OFFLINE: string = 'OFFLINE'
const STATUS_UNKNOWN: string = 'UNKNOWN'

// ---- 设计令牌（大厂质感：统一色彩/间距/圆角）----
const COLOR_PRIMARY: string = '#2f6bff'
const COLOR_SUCCESS: string = '#16a34a'
const COLOR_DANGER: string = '#ef4444'
const COLOR_WARNING: string = '#f59e0b'
const COLOR_INK: string = '#0f172a'
const COLOR_INK_SOFT: string = '#64748b'
const COLOR_LINE: string = '#e8ecf3'
const COLOR_DARK_BLUE: string = '#1e3a8a'   // 昏暗=深蓝（环境页明暗状态）
const COLOR_SKY: string = '#0ea5e9'         // 湿度/趋势蓝
const COLOR_BG: string = '#f5f5f5'          // 页面背景灰
const CARD_RADIUS: number = 16
const TASK_PENDING_AUTHORIZATION: string = 'PENDING_AUTHORIZATION'
const TASK_RUNNING: string = 'RUNNING'
const TASK_SUCCESS: string = 'SUCCESS'
const TASK_FAILED: string = 'FAILED'
const TASK_UNKNOWN: string = 'UNKNOWN'
const TASK_NEEDS_INPUT: string = 'NEEDS_INPUT'
const TASK_DENIED: string = 'DENIED'

// 环境页 24h 演示趋势数据（仅 UI 演示；真实模式由回读快照驱动）
const DEMO_TEMP_24H: number[] = [22.1, 22.3, 22.0, 21.8, 21.9, 22.2, 22.6, 23.1, 23.8, 24.2, 24.5, 24.8, 25.0, 24.9, 24.7, 24.4, 24.2, 24.0, 23.7, 23.5, 23.2, 23.0, 22.8, 24.6]
const DEMO_HUMI_24H: number[] = [58, 57, 57, 56, 56, 55, 55, 54, 54, 55, 56, 56, 57, 58, 58, 59, 59, 60, 60, 59, 58, 57, 56, 55]

interface LightReported {
  power: string
}

interface LightActuator {
  reported: LightReported
}

interface LightingActuators {
  light: LightActuator
}

interface LightingSensors {
  motion_detected: boolean
  is_bright: boolean
}

interface LightingDeviceState {
  schema_version: string
  type: string
  device_id: string
  boot_id: string
  seq: number
  uptime_ms: number
  sensors: LightingSensors
  actuators: LightingActuators
  control_mode: string
}

interface EnvironmentSensors {
  temperature: number
  humidity: number
}

interface EnvironmentDeviceState {
  schema_version: string
  type: string
  device_id: string
  boot_id: string
  seq: number
  uptime_ms: number
  sensors: EnvironmentSensors
}

interface GatewayStateMsg {
  availability: string
  last_state_age_ms: number
  received_at?: string
}

interface LightingSnapshot {
  device: LightingDeviceState
  gateway: GatewayStateMsg
}

interface EnvironmentSnapshot {
  device: EnvironmentDeviceState
  gateway: GatewayStateMsg
}

interface SnapshotEnvelope {
  device_id: string
  profile: string
  schema_version: string
  snapshot: LightingSnapshot | EnvironmentSnapshot
}

interface AgentRequestPayload {
  request_id: string
  device_id: string
  principal: string
  text: string
}

interface AuthorizationPayload {
  request_id: string
  approved: boolean
  principal: string
}

interface TaskRecord {
  request_id: string
  device_id: string
  status: string
  detail: string
  outcome: string | null
  snapshot: SnapshotEnvelope | null
}

interface EventLogItem {
  time: string
  kind: string
  content: string
}

// 对话界面消息（类 DeepSeek Harness 聊天）：role = user | agent
interface ChatMessage {
  role: string
  text: string
  time: string
}

// 环境状态指标（数据驱动：新增指标只需在 rebuildEnvMetrics() 里加一项，网格自动布局）
interface EnvMetric {
  key: string
  label: string
  value: string
  color: string
  flash: boolean
  icon: string      // 传感器图标：👤 PIR / ☀️🌙 明暗 / 🌡️ 温度 / 💧 湿度
  syncing: boolean  // 数据为 "--" 时展示"正在同步…"
}

class AuthRequest {
  title: string = '实体动作授权'
  message: string = ''
  requestId: string = ''
  deviceId: string = ''
  retryDecision: boolean | null = null
}

interface AgentDeploymentConfig {
  baseUrl: string
  apiToken: string
  principal: string
  lightingDeviceId: string
  environmentDeviceId: string
}

class AgentDeployment {
  static readonly BASE_URL_KEY: string = 'jbg.productAgent.baseUrl'
  static readonly API_TOKEN_KEY: string = 'jbg.productAgent.apiToken'
  static readonly PRINCIPAL_KEY: string = 'jbg.productAgent.principal'
  static readonly LIGHTING_DEVICE_KEY: string = 'jbg.productAgent.lightingDeviceId'
  static readonly ENVIRONMENT_DEVICE_KEY: string = 'jbg.productAgent.environmentDeviceId'
  static readonly ACTIVE_REQUEST_KEY: string = 'jbg.productAgent.activeRequestId'
  static readonly ACTIVE_DEVICE_KEY: string = 'jbg.productAgent.activeDeviceId'
  static readonly AUTHORIZATION_DECISION_KEY: string = 'jbg.productAgent.authorizationDecision'

  static load(): AgentDeploymentConfig {
    let baseUrl: string = AgentDeployment.required(AgentDeployment.BASE_URL_KEY, 'Product Agent 地址')
    while (baseUrl.endsWith('/')) {
      baseUrl = baseUrl.slice(0, baseUrl.length - 1)
    }
    if (!(baseUrl.startsWith('http://') || baseUrl.startsWith('https://')) ||
      baseUrl.indexOf('?') >= 0 || baseUrl.indexOf('#') >= 0) {
      throw new Error('Product Agent 地址必须是无 query/fragment 的 http(s) base URL')
    }
    return {
      baseUrl: baseUrl,
      apiToken: AgentDeployment.required(AgentDeployment.API_TOKEN_KEY, 'Agent API Token'),
      principal: AgentDeployment.required(AgentDeployment.PRINCIPAL_KEY, 'Agent principal'),
      lightingDeviceId: AgentDeployment.required(AgentDeployment.LIGHTING_DEVICE_KEY, '灯光逻辑设备 ID'),
      environmentDeviceId: AgentDeployment.required(AgentDeployment.ENVIRONMENT_DEVICE_KEY, '环境逻辑设备 ID')
    }
  }

  static activeRequestId(): string {
    return AgentDeployment.optional(AgentDeployment.ACTIVE_REQUEST_KEY, '')
  }

  static activeDeviceId(): string {
    return AgentDeployment.optional(AgentDeployment.ACTIVE_DEVICE_KEY, '')
  }

  static rememberRequest(requestId: string, deviceId: string): void {
    AppStorage.setOrCreate<string>(AgentDeployment.ACTIVE_REQUEST_KEY, requestId)
    AppStorage.setOrCreate<string>(AgentDeployment.ACTIVE_DEVICE_KEY, deviceId)
  }

  static beginRequest(requestId: string, deviceId: string): void {
    AgentDeployment.rememberRequest(requestId, deviceId)
    AppStorage.setOrCreate<string>(AgentDeployment.AUTHORIZATION_DECISION_KEY, '')
  }

  static bindingMatches(requestId: string, deviceId: string): boolean {
    return requestId.length > 0 && deviceId.length > 0 &&
      AgentDeployment.activeRequestId() === requestId &&
      AgentDeployment.activeDeviceId() === deviceId
  }

  static rememberAuthorizationDecision(approved: boolean): void {
    AppStorage.setOrCreate<string>(AgentDeployment.AUTHORIZATION_DECISION_KEY, approved ? 'APPROVED' : 'DENIED')
  }

  static authorizationDecision(): boolean | null {
    const value: string = AgentDeployment.optional(AgentDeployment.AUTHORIZATION_DECISION_KEY, '')
    if (value === 'APPROVED') {
      return true
    }
    if (value === 'DENIED') {
      return false
    }
    return null
  }

  static clearRequest(): void {
    AppStorage.setOrCreate<string>(AgentDeployment.ACTIVE_REQUEST_KEY, '')
    AppStorage.setOrCreate<string>(AgentDeployment.ACTIVE_DEVICE_KEY, '')
    AppStorage.setOrCreate<string>(AgentDeployment.AUTHORIZATION_DECISION_KEY, '')
  }

  private static required(key: string, label: string): string {
    const raw: string | undefined = AppStorage.get<string>(key)
    const value: string = raw === undefined ? '' : raw.trim()
    if (value.length === 0) {
      throw new Error(label + '未由部署层注入（AppStorage key: ' + key + '）')
    }
    return value
  }

  private static optional(key: string, fallback: string): string {
    const raw: string | undefined = AppStorage.get<string>(key)
    if (raw === undefined || raw.trim().length === 0) {
      return fallback
    }
    return raw.trim()
  }
}

interface DemoStoredRequest {
  payload: AgentRequestPayload
  task: TaskRecord
}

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
  private requests: Map<string, DemoStoredRequest> = new Map<string, DemoStoredRequest>()

  getLightingSnapshot(deviceId: string): Promise<SnapshotEnvelope> {
    return new Promise<SnapshotEnvelope>((resolve: (value: SnapshotEnvelope) => void) => {
      setTimeout(() => { resolve(this.lightingEnvelope(deviceId)) }, 150)
    })
  }

  getEnvironmentSnapshot(deviceId: string): Promise<SnapshotEnvelope> {
    return new Promise<SnapshotEnvelope>((resolve: (value: SnapshotEnvelope) => void) => {
      setTimeout(() => {
        this.seq = this.seq + 1
        const snapshot: EnvironmentSnapshot = {
          device: {
            schema_version: '0.2-env-draft1',
            type: 'state',
            device_id: deviceId,
            boot_id: 'demo-env-boot',
            seq: this.seq,
            uptime_ms: this.seq * 1000,
            sensors: { temperature: 24.6, humidity: 55.2 }
          },
          gateway: { availability: STATUS_ONLINE, last_state_age_ms: 100 }
        }
        resolve({
          device_id: deviceId,
          profile: 'environment',
          schema_version: '0.2-env-draft1',
          snapshot: snapshot
        })
      }, 150)
    })
  }

  submit(payload: AgentRequestPayload): Promise<TaskRecord> {
    const existing: DemoStoredRequest | undefined = this.requests.get(payload.request_id)
    if (existing !== undefined) {
      return Promise.resolve(existing.task)
    }
    const task: TaskRecord = {
      request_id: payload.request_id,
      device_id: payload.device_id,
      status: TASK_PENDING_AUTHORIZATION,
      detail: 'authorization required (demo)',
      outcome: null,
      snapshot: null
    }
    this.requests.set(payload.request_id, { payload: payload, task: task })
    return Promise.resolve(task)
  }

  authorize(decision: AuthorizationPayload): Promise<TaskRecord> {
    const stored: DemoStoredRequest | undefined = this.requests.get(decision.request_id)
    if (stored === undefined) {
      return Promise.reject(new Error('demo task not found'))
    }
    if (decision.principal !== stored.payload.principal) {
      return Promise.reject(new Error('demo principal mismatch'))
    }
    if (!decision.approved) {
      stored.task = {
        request_id: stored.task.request_id,
        device_id: stored.task.device_id,
        status: TASK_DENIED,
        detail: 'not authorized (demo)',
        outcome: 'Denied',
        snapshot: null
      }
      return Promise.resolve(stored.task)
    }
    return new Promise<TaskRecord>((resolve: (value: TaskRecord) => void) => {
      setTimeout(() => {
        const text: string = stored.payload.text
        if (text.indexOf('AUTO') >= 0) {
          this.mode = 'AUTO'
          this.applyAutoRule()
        } else if (text.indexOf('REMOTE') >= 0) {
          this.mode = 'REMOTE'
        } else if (text.indexOf('开灯') >= 0) {
          this.mode = 'REMOTE'
          this.power = 'ON'
        } else if (text.indexOf('关灯') >= 0) {
          this.mode = 'REMOTE'
          this.power = 'OFF'
        } else {
          stored.task = {
            request_id: stored.task.request_id,
            device_id: stored.task.device_id,
            status: TASK_NEEDS_INPUT,
            detail: '演示 Agent 无法理解该请求',
            outcome: 'NeedsInput',
            snapshot: null
          }
          resolve(stored.task)
          return
        }
        stored.task = {
          request_id: stored.task.request_id,
          device_id: stored.task.device_id,
          status: TASK_SUCCESS,
          detail: 'demo action completed',
          outcome: 'Completed',
          snapshot: this.lightingEnvelope(stored.payload.device_id)
        }
        resolve(stored.task)
      }, 300)
    })
  }

  task(requestId: string): Promise<TaskRecord> {
    const stored: DemoStoredRequest | undefined = this.requests.get(requestId)
    if (stored === undefined) {
      return Promise.reject(new Error('demo task not found'))
    }
    return Promise.resolve(stored.task)
  }

  simulateMotionEvent(): void {
    this.motion = !this.motion
    if (this.mode === 'AUTO') {
      this.applyAutoRule()
    }
  }

  private lightingEnvelope(deviceId: string): SnapshotEnvelope {
    this.seq = this.seq + 1
    const sensors: LightingSensors = { motion_detected: this.motion, is_bright: this.bright }
    const reported: LightReported = { power: this.power }
    const light: LightActuator = { reported: reported }
    const actuators: LightingActuators = { light: light }
    const device: LightingDeviceState = {
      schema_version: '0.1-rc1',
      type: 'state',
      device_id: deviceId,
      boot_id: 'demo-light-boot',
      seq: this.seq,
      uptime_ms: this.seq * 1000,
      sensors: sensors,
      actuators: actuators,
      control_mode: this.mode
    }
    const gateway: GatewayStateMsg = { availability: STATUS_ONLINE, last_state_age_ms: 100 }
    const snapshot: LightingSnapshot = {
      device: device,
      gateway: gateway
    }
    return {
      device_id: deviceId,
      profile: 'lighting',
      schema_version: '0.1-rc1',
      snapshot: snapshot
    }
  }

  private applyAutoRule(): void {
    this.power = this.motion && !this.bright ? 'ON' : 'OFF'
  }
}

class AgentHttpError extends Error {
  readonly statusCode: number

  constructor(statusCode: number, message: string) {
    super(message)
    this.statusCode = statusCode
  }
}

class AgentClient {
  static demo: boolean = false
  static base: string = ''
  static apiToken: string = ''
  static principal: string = ''
  static lightingDeviceId: string = ''
  static environmentDeviceId: string = ''

  static configure(demo: boolean): void {
    AgentClient.demo = demo
    AgentClient.base = ''
    AgentClient.apiToken = ''
    AgentClient.principal = ''
    AgentClient.lightingDeviceId = ''
    AgentClient.environmentDeviceId = ''
    if (demo) {
      // Explicit offline fixtures never provide defaults for the real client.
      AgentClient.principal = 'demo-user'
      AgentClient.lightingDeviceId = 'demo-lighting'
      AgentClient.environmentDeviceId = 'demo-environment'
      return
    }
    const deployment: AgentDeploymentConfig = AgentDeployment.load()
    AgentClient.base = deployment.baseUrl
    AgentClient.apiToken = deployment.apiToken
    AgentClient.principal = deployment.principal
    AgentClient.lightingDeviceId = deployment.lightingDeviceId
    AgentClient.environmentDeviceId = deployment.environmentDeviceId
  }

  static getLightingSnapshot(): Promise<SnapshotEnvelope> {
    if (AgentClient.demo) {
      return DemoAgent.get().getLightingSnapshot(AgentClient.lightingDeviceId)
    }
    return AgentClient.getSnapshot(AgentClient.lightingDeviceId, 'lighting', '0.1-rc1')
  }

  static getEnvironmentSnapshot(): Promise<SnapshotEnvelope> {
    if (AgentClient.demo) {
      return DemoAgent.get().getEnvironmentSnapshot(AgentClient.environmentDeviceId)
    }
    return AgentClient.getSnapshot(AgentClient.environmentDeviceId, 'environment', '0.2-env-draft1')
  }

  static submitRequest(deviceId: string, text: string): Promise<TaskRecord> {
    const requestId: string = AgentClient.genRequestId()
    const payload: AgentRequestPayload = {
      request_id: requestId,
      device_id: deviceId,
      principal: AgentClient.principal,
      text: text
    }
    AgentDeployment.beginRequest(requestId, deviceId)
    if (AgentClient.demo) {
      return DemoAgent.get().submit(payload)
        .then((task: TaskRecord) => AgentClient.validateTask(task, requestId, deviceId))
    }
    return AgentClient.httpPost('/api/v1/requests', JSON.stringify(payload))
      .then((txt: string) => AgentClient.parseTask(txt, requestId, deviceId))
      .catch((e: Error) => AgentClient.recoverUncertainPost(requestId, e, deviceId))
  }

  static authorize(requestId: string, deviceId: string, approved: boolean): Promise<TaskRecord> {
    if (!AgentDeployment.bindingMatches(requestId, deviceId)) {
      return Promise.reject(new Error('active task request_id/device_id binding mismatch'))
    }
    const payload: AuthorizationPayload = {
      request_id: requestId,
      approved: approved,
      principal: AgentClient.principal
    }
    AgentDeployment.rememberAuthorizationDecision(approved)
    if (AgentClient.demo) {
      return DemoAgent.get().authorize(payload)
        .then((task: TaskRecord) => AgentClient.validateTask(task, requestId, deviceId))
    }
    return AgentClient.httpPost('/api/v1/authorizations', JSON.stringify(payload))
      .then((txt: string) => AgentClient.parseTask(txt, requestId, deviceId))
      .catch((e: Error) => AgentClient.recoverUncertainPost(requestId, e, deviceId))
  }

  static getTask(requestId: string, deviceId: string): Promise<TaskRecord> {
    if (!AgentDeployment.bindingMatches(requestId, deviceId)) {
      return Promise.reject(new Error('active task request_id/device_id binding mismatch'))
    }
    return AgentClient.getTaskValidated(requestId, deviceId)
  }

  static authorizationDecision(): boolean | null {
    return AgentDeployment.authorizationDecision()
  }

  private static getTaskValidated(requestId: string, expectedDeviceId: string | null): Promise<TaskRecord> {
    if (AgentClient.demo) {
      return DemoAgent.get().task(requestId)
        .then((task: TaskRecord) => AgentClient.validateTask(task, requestId, expectedDeviceId))
    }
    return AgentClient.httpGet('/api/v1/tasks?request_id=' + encodeURIComponent(requestId))
      .then((txt: string) => AgentClient.parseTask(txt, requestId, expectedDeviceId))
  }

  static awaitTask(record: TaskRecord, remaining: number = TASK_POLL_LIMIT): Promise<TaskRecord> {
    if (record.status === TASK_UNKNOWN) {
      // POST 可能已到达下游：只查询同一 request_id，不重提请求。
      return AgentClient.getTask(record.request_id, record.device_id).catch((e: Error) => record)
    }
    if (record.status !== TASK_RUNNING && record.status !== TASK_PENDING_AUTHORIZATION) {
      return Promise.resolve(record)
    }
    if (remaining <= 0) {
      return Promise.resolve(record)
    }
    return AgentClient.delay(TASK_POLL_INTERVAL_MS)
      .then(() => AgentClient.getTask(record.request_id, record.device_id))
      .then((next: TaskRecord) => AgentClient.awaitTask(next, remaining - 1))
  }

  static activeRequestId(): string {
    return AgentDeployment.activeRequestId()
  }

  static finishTask(record: TaskRecord): void {
    if (record.status !== TASK_UNKNOWN && record.status !== TASK_RUNNING &&
      record.status !== TASK_PENDING_AUTHORIZATION &&
      AgentDeployment.bindingMatches(record.request_id, record.device_id)) {
      AgentDeployment.clearRequest()
    }
  }

  private static getSnapshot(deviceId: string, profile: string, schemaVersion: string): Promise<SnapshotEnvelope> {
    const path: string = '/api/v1/snapshot?device_id=' + encodeURIComponent(deviceId)
    return AgentClient.httpGet(path).then((txt: string) => {
      const envelope: SnapshotEnvelope = AgentClient.parseSnapshot(txt)
      if (envelope.device_id !== deviceId || envelope.profile !== profile ||
        envelope.schema_version !== schemaVersion) {
        throw new Error('Product Agent snapshot profile/schema/device mismatch')
      }
      return envelope
    })
  }

  private static recoverUncertainPost(
    requestId: string,
    error: Error,
    expectedDeviceId: string | null
  ): Promise<TaskRecord> {
    if (error instanceof AgentHttpError && error.statusCode >= 400 && error.statusCode < 500) {
      // 明确 4xx 表示 Product Agent 确定拒绝；不得把它伪装为不确定提交。
      return Promise.reject(error)
    }
    // 5xx、超时、网络错误和成功响应解析异常都不能证明 POST 未到达。
    // 只查询同一 request_id；submit 恢复还必须绑定原 device_id。
    return AgentClient.getTaskValidated(requestId, expectedDeviceId)
  }

  private static parseTask(
    text: string,
    expectedRequestId: string,
    expectedDeviceId: string | null
  ): TaskRecord {
    const task: TaskRecord = JSON.parse(text) as TaskRecord
    return AgentClient.validateTask(task, expectedRequestId, expectedDeviceId)
  }

  private static validateTask(
    task: TaskRecord,
    expectedRequestId: string,
    expectedDeviceId: string | null
  ): TaskRecord {
    if (typeof task.request_id !== 'string' || typeof task.device_id !== 'string' ||
      typeof task.status !== 'string' || task.request_id.length === 0 || task.device_id.length === 0 ||
      !AgentClient.validTaskStatus(task.status)) {
      throw new Error('Product Agent returned an invalid TaskRecord')
    }
    if (task.request_id !== expectedRequestId) {
      throw new Error('Product Agent TaskRecord request_id mismatch')
    }
    if (expectedDeviceId !== null && task.device_id !== expectedDeviceId) {
      throw new Error('Product Agent TaskRecord device_id mismatch')
    }
    return task
  }

  private static parseSnapshot(text: string): SnapshotEnvelope {
    const envelope: SnapshotEnvelope = JSON.parse(text) as SnapshotEnvelope
    if (envelope.profile === 'lighting' && envelope.schema_version === '0.1-rc1') {
      const lighting: LightingSnapshot = envelope.snapshot as LightingSnapshot
      if (lighting.device.schema_version !== '0.1-rc1') {
        throw new Error('lighting snapshot schema mismatch')
      }
      return envelope
    }
    if (envelope.profile === 'environment' && envelope.schema_version === '0.2-env-draft1') {
      const environment: EnvironmentSnapshot = envelope.snapshot as EnvironmentSnapshot
      const temperature: number = environment.device.sensors.temperature
      const humidity: number = environment.device.sensors.humidity
      if (environment.device.schema_version !== '0.2-env-draft1' ||
        temperature < -40 || temperature > 125 || humidity < 0 || humidity > 100) {
        throw new Error('environment snapshot violates 0.2-env-draft1')
      }
      return envelope
    }
    throw new Error('unsupported Product Agent snapshot profile/schema')
  }

  private static validTaskStatus(status: string): boolean {
    return status === TASK_PENDING_AUTHORIZATION || status === TASK_RUNNING || status === TASK_SUCCESS ||
      status === TASK_FAILED || status === TASK_UNKNOWN || status === TASK_NEEDS_INPUT || status === TASK_DENIED
  }

  private static deploymentIsCurrent(): boolean {
    try {
      const current: AgentDeploymentConfig = AgentDeployment.load()
      return current.baseUrl === AgentClient.base && current.apiToken === AgentClient.apiToken &&
        current.principal === AgentClient.principal &&
        current.lightingDeviceId === AgentClient.lightingDeviceId &&
        current.environmentDeviceId === AgentClient.environmentDeviceId
    } catch (_) {
      return false
    }
  }

  private static httpGet(path: string): Promise<string> {
    if (!AgentClient.deploymentIsCurrent()) {
      return Promise.reject(new Error('部署配置已改变或缺失，请重新载入页面'))
    }
    const req = http.createHttp()
    return new Promise<string>((resolve: (value: string) => void, reject: (reason?: Object) => void) => {
      const options: http.HttpRequestOptions = {
        method: http.RequestMethod.GET,
        header: {
          'Accept': 'application/json',
          'Authorization': 'Bearer ' + AgentClient.apiToken
        },
        connectTimeout: 5000,
        readTimeout: 8000
      }
      req.request(AgentClient.base + path, options)
        .then((response: http.HttpResponse) => {
          if (response.responseCode === 200) {
            resolve(response.result as string)
          } else {
            const detail: string = typeof response.result === 'string' && response.result.length > 0
              ? response.result
              : 'Product Agent HTTP ' + response.responseCode.toString()
            reject(new AgentHttpError(response.responseCode, detail))
          }
        })
        .catch((e: Error) => { reject(e) })
        .finally(() => { req.destroy() })
    })
  }

  private static httpPost(path: string, body: string): Promise<string> {
    if (!AgentClient.deploymentIsCurrent()) {
      return Promise.reject(new Error('部署配置已改变或缺失，请重新载入页面'))
    }
    const req = http.createHttp()
    return new Promise<string>((resolve: (value: string) => void, reject: (reason?: Object) => void) => {
      const options: http.HttpRequestOptions = {
        method: http.RequestMethod.POST,
        header: {
          'Accept': 'application/json',
          'Authorization': 'Bearer ' + AgentClient.apiToken,
          'Content-Type': 'application/json'
        },
        extraData: body,
        connectTimeout: 5000,
        readTimeout: 10000
      }
      req.request(AgentClient.base + path, options)
        .then((response: http.HttpResponse) => {
          if (response.responseCode === 200 || response.responseCode === 202) {
            resolve(response.result as string)
          } else {
            const detail: string = typeof response.result === 'string' && response.result.length > 0
              ? response.result
              : 'Product Agent HTTP ' + response.responseCode.toString()
            reject(new AgentHttpError(response.responseCode, detail))
          }
        })
        .catch((e: Error) => { reject(e) })
        .finally(() => { req.destroy() })
    })
  }

  private static delay(ms: number): Promise<void> {
    return new Promise<void>((resolve: () => void) => { setTimeout(() => { resolve() }, ms) })
  }

  private static genRequestId(): string {
    return 'ui-' + new Date().getTime().toString() + '-' + Math.floor(Math.random() * 100000).toString()
  }
}

// ---------------------------------------------------------------------------
// Product Agent 返回 PENDING_AUTHORIZATION 后的用户授权弹窗。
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
        .fontSize(24)
        .fontWeight(FontWeight.Bold)
        .fontColor(COLOR_INK)
      Text(this.req.message)
        .fontSize(17)
        .fontColor('#5b6b84')
        .lineHeight(20)
        .margin({ top: 12 })
      if (this.req.requestId.length > 0) {
        Text('request_id: ' + this.req.requestId)
          .fontSize(13)
          .fontColor('#8a94a6')
          .margin({ top: 8 })
      }
      Row({ space: 16 }) {
        Button(this.req.retryDecision === null ? '拒绝' : '稍后')
          .fontSize(17)
          .backgroundColor('#eef2f7')
          .fontColor('#5b6b84')
          .layoutWeight(1)
          .onClick(() => {
            this.controller.close()
            if (this.req.retryDecision === null) {
              this.onCancel()
            }
          })
        Button(this.req.retryDecision === null ? '确认授权' :
          (this.req.retryDecision ? '重试原授权' : '重试原拒绝'))
          .fontSize(17)
          .backgroundColor(COLOR_DANGER)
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
// 局域网连接设置弹窗（免 HDC / 免命令行修改电脑 IP）
// ---------------------------------------------------------------------------
@CustomDialog
struct ConnectionConfigDialog {
  controller: CustomDialogController
  @State pcIp: string = ''
  @State testStatus: string = ''
  onSave: (newIp: string) => void = () => {}

  aboutToAppear(): void {
    const base: string = (AppStorage.get<string>('jbg.productAgent.baseUrl') ?? '').trim()
    const reg: RegExp = new RegExp('https?://([^:/]+)')
    const match: RegExpMatchArray | null = base.match(reg)
    if (match !== null && match[1] !== undefined) {
      this.pcIp = match[1]
    }
  }

  build() {
    Column({ space: 14 }) {
      Text('电脑连接设置')
        .fontSize(22)
        .fontWeight(FontWeight.Bold)
        .fontColor(COLOR_INK)

      Text('通过手机热点/局域网直连现场电脑服务，无需 USB 数据线')
        .fontSize(14)
        .fontColor('#64748b')

      Column({ space: 6 }) {
        Text('电脑局域网 IP:')
          .fontSize(14)
          .fontColor('#334155')
        TextInput({ text: this.pcIp, placeholder: '如: agent.example.test' })
          .height(44)
          .fontSize(16)
          .backgroundColor('#f1f5f9')
          .borderRadius(8)
          .onChange((val: string) => { this.pcIp = val.trim() })
      }
      .alignItems(HorizontalAlign.Start)
      .width('100%')

      if (this.testStatus.length > 0) {
        Text(this.testStatus)
          .fontSize(14)
          .fontColor(this.testStatus.indexOf('成功') >= 0 ? COLOR_SUCCESS : COLOR_DANGER)
      }

      Row({ space: 12 }) {
        Button('测试连接')
          .fontSize(15)
          .backgroundColor('#e2e8f0')
          .fontColor(COLOR_INK)
          .layoutWeight(1)
          .onClick(() => {
            this.testConnection()
          })

        Button('保存并连接')
          .fontSize(15)
          .backgroundColor(COLOR_PRIMARY)
          .fontColor(Color.White)
          .layoutWeight(1)
          .onClick(() => {
            this.controller.close()
            this.onSave(this.pcIp)
          })
      }
      .width('100%')
      .margin({ top: 10 })
    }
    .padding(20)
    .width('85%')
    .backgroundColor(Color.White)
    .borderRadius(16)
  }

  private testConnection(): void {
    if (this.pcIp.length === 0) {
      this.testStatus = '请输入有效的电脑 IP'
      return
    }
    this.testStatus = '正在探测...'
    const req: http.HttpRequest = http.createHttp()
    req.request(`http://${this.pcIp}:8795/api/v1/snapshot?device_id=room_node_01`, {
      method: http.RequestMethod.GET,
      connectTimeout: 2500,
      readTimeout: 2500
    }, (err: Error, data: http.HttpResponse) => {
      req.destroy()
      if (err || data.responseCode !== 200) {
        this.testStatus = '连接失败: ' + (err ? err.message : `HTTP ${data.responseCode}`)
      } else {
        this.testStatus = '连接成功 (HTTP 200)'
      }
    })
  }
}

// ---------------------------------------------------------------------------
// 主页面
// ---------------------------------------------------------------------------
@Entry
@Component
struct Index {
  // ---------- 状态（@State，驱动 UI）----------
  @State deviceName: string = AgentClient.lightingDeviceId
  @State availability: string = STATUS_UNKNOWN   // ONLINE / STALE / OFFLINE / UNKNOWN
  @State lastUpdateText: string = '--:--:--'
  @State apiError: boolean = false
  @State deploymentReady: boolean = false
  @State deploymentError: string = ''
  @State demoMode: boolean = false

  @State motionDetected: boolean = false
  @State isBright: boolean = true

  @State environmentDeviceName: string = AgentClient.environmentDeviceId
  @State environmentAvailability: string = STATUS_UNKNOWN
  @State environmentError: boolean = false
  @State temperatureText: string = '--'
  @State humidityText: string = '--'
  @State environmentUpdateText: string = '--:--:--'

  @State lightOn: boolean = false
  @State lightCmdState: string = 'IDLE'          // IDLE | SENDING | SUCCESS | FAILED | UNKNOWN
  @State lightCmdMsg: string = ''

  @State controlMode: string = 'AUTO'
  @State modeCmdState: string = 'IDLE'           // IDLE | SENDING | SUCCESS | FAILED | UNKNOWN
  @State modeCmdMsg: string = ''

  @State textCmdState: string = 'IDLE'           // IDLE | SENDING | SUCCESS | FAILED | UNKNOWN
  @State textCmdMsg: string = ''
  @State draftText: string = ''                  // 自由文本对话输入

  @State logs: EventLogItem[] = []

  // 对话消息流（类聊天界面）；showLog 控制是否显示事件日志卡片
  @State messages: ChatMessage[] = []
  @State showLog: boolean = false

  // 环境状态指标（两行自适应网格的数据源）
  @State envMetrics: EnvMetric[] = []

  // 收到事件时卡片闪烁
  @State flashMotion: boolean = false
  @State flashBright: boolean = false
  @State flashLight: boolean = false

  // 响应式布局：窗口宽度 >= 600vp 时切换为双列（平板/横屏），否则单列（手机竖屏）
  @State isWide: boolean = false
  private wideQuery: mediaquery.MediaQueryListener | null = null
  // 视图切换：home 首页（灯控+入口） / chat 对话界面 / env 环境状态界面
  @State currentView: string = 'home'
  private msgScroller: Scroller = new Scroller()

  // 环境页 24h 迷你趋势图 Canvas 上下文（演示曲线）
  private sparkCtxTemp: CanvasRenderingContext2D = new CanvasRenderingContext2D(new RenderingContextSettings(true))
  private sparkCtxHumi: CanvasRenderingContext2D = new CanvasRenderingContext2D(new RenderingContextSettings(true))
  private trendCtxTemp: CanvasRenderingContext2D = new CanvasRenderingContext2D(new RenderingContextSettings(true))
  private trendCtxHumi: CanvasRenderingContext2D = new CanvasRenderingContext2D(new RenderingContextSettings(true))

  // ---------- 语音（小星：本地唤醒 → 平板采集 → 电脑 relay → 云端 ASR）----------
  // 最终文本与键盘输入共用同一条 Product Agent 入口；平板不持有 Gateway/IoTDA 凭据。
  @State voiceState: string = VoiceState.IDLE
  @State voiceDetail: string = ''
  @State voiceTranscript: string = ''
  @State voiceConfigError: string = ''
  private voiceController: VoiceController | null = null
  private voiceSession: RelayVoiceSession | null = null
  // 语音唤醒后的动作免二次确认：置位后 PENDING_AUTHORIZATION 直接由本地唤醒代替人工点击，
  // 但仍然是同一条 /api/v1/authorizations 调用，没有绕过 Agent 的授权闸门。
  private voiceAutoApprove: boolean = false
  // 任务长时间无终态时的轮询计数：超过上限就释放请求入口，避免把语音入口永久锁死。
  private taskRecoveryAttempts: number = 0

  // ---------- 非响应式内部状态 ----------
  private pollTimer: number = -1
  private taskTimer: number = -1
  private flashTimers: number[] = []
  private refreshing: boolean = false
  private pageActive: boolean = false
  private authRequest: AuthRequest = new AuthRequest()
  private pendingActionKind: string = ''
  private pendingRequestId: string = ''
  private pendingDeviceId: string = ''
  private pendingAuthorizationDecision: boolean | null = null
  private pendingLightPrevious: boolean = false
  private pendingModePrevious: string = 'AUTO'
  // UNKNOWN 任务的目标值：回读确认时用于判断是否达到目标，不臆断成败。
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

  connectionDialogCtrl: CustomDialogController = new CustomDialogController({
    builder: ConnectionConfigDialog({
      onSave: (newIp: string): void => {
        this.saveAndReloadIp(newIp)
      }
    }),
    alignment: DialogAlignment.Center,
    autoCancel: true,
    customStyle: false
  })

  @StorageProp('jbg.app.foregroundEpoch')
  @Watch('onForegroundResume')
  foregroundEpoch: number = 0

  private onForegroundResume(): void {
    if (this.pageActive && this.voiceController !== null) {
      if (this.voiceState === VoiceState.IDLE) {
        this.startVoiceListening()
        this.addLog('VOICE', '前台恢复：已重新武装端侧唤醒监听')
      }
    }
  }

  private saveAndReloadIp(newIp: string): void {
    const ip: string = newIp.trim()
    if (ip.length === 0 || ip.length > 253 || !/^[A-Za-z0-9.-]+$/.test(ip)) {
      promptAction.showToast({ message: '请输入有效的 IPv4 地址或主机名', duration: 2000 })
      return
    }
    for (const label of ip.split('.')) {
      if (!/^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(label)) {
        promptAction.showToast({ message: '主机名格式无效', duration: 2000 })
        return
      }
    }
    if (/^[0-9.]+$/.test(ip)) {
      const octets: string[] = ip.split('.')
      if (octets.length !== 4) {
        return
      }
      for (const octet of octets) {
        if (parseInt(octet, 10) > 255) {
          return
        }
      }
    }
    // Explicit session-only host change; principal/device IDs/tokens stay injected.
    AppStorage.setOrCreate<string>('jbg.productAgent.baseUrl', 'http://' + ip + ':8795')
    AppStorage.setOrCreate<string>('jbg.voice.relayUrl', 'ws://' + ip + ':8796')

    this.configureClient(this.demoMode)
    this.refresh()
    this.stopVoiceListening()
    this.configureVoice()
    if (this.voiceController !== null) {
      this.startVoiceListening()
    }
    promptAction.showToast({ message: '已更新电脑连接: ' + ip, duration: 2000 })
    this.addLog('SYSTEM', '用户手动更新电脑 IP 为 ' + ip)
  }

  // ---------- 生命周期 ----------
  aboutToAppear(): void {
    this.pageActive = true
    this.wideQuery = mediaquery.matchMediaSync('(width >= 600vp)')
    this.wideQuery.on('change', (result: mediaquery.MediaQueryResult) => {
      this.isWide = result.matches
    })
    this.isWide = this.wideQuery.matches
    this.configureClient(this.demoMode)
    this.refresh()
    this.rebuildEnvMetrics()
    this.pollTimer = setInterval(() => { this.refresh() }, POLL_INTERVAL_MS)
    this.resumeActiveTask()
    this.configureVoice()
    // 进页面即自动武装：端侧离线 Native KWS 常驻监听「小星小星」，唤醒后才开云端识别。
    // 这样用户不需要先点一次「开始聆听」，一条指令结束后也会自动回到等待唤醒词。
    if (this.voiceController !== null) {
      this.startVoiceListening()
      this.addLog('VOICE', '端侧 Native KWS 已武装，直接说「小星小星」唤醒')
    }
    this.addLog('SYSTEM', '页面已加载，按 Product Agent HTTP MVP 开始轮询（3s）')
    this.pushMessage('agent',
      '您好，我是 Product Agent。可以用自然语言告诉我想做什么，例如「开灯」「把灯调成自动模式」「屋里有点暗」；涉及实体动作会先请求您的授权。')
  }

  aboutToDisappear(): void {
    this.pageActive = false
    this.stopVoiceListening()
    if (this.wideQuery !== null) {
      this.wideQuery.off('change')
      this.wideQuery = null
    }
    if (this.pollTimer !== -1) {
      clearInterval(this.pollTimer)
      this.pollTimer = -1
    }
    if (this.taskTimer !== -1) {
      clearTimeout(this.taskTimer)
      this.taskTimer = -1
    }
    for (const t of this.flashTimers) {
      clearTimeout(t)
    }
    this.flashTimers = []
    try {
      this.authDialogCtrl.close()
    } catch (e) {
      // 生命周期清理不应因弹窗已经关闭而中断。
    }
  }

  private configureClient(demo: boolean): void {
    try {
      AgentClient.configure(demo)
      this.deploymentReady = true
      this.deploymentError = ''
      this.apiError = false
      this.deviceName = AgentClient.lightingDeviceId
      this.environmentDeviceName = AgentClient.environmentDeviceId
    } catch (e) {
      this.deploymentReady = false
      this.apiError = true
      this.deploymentError = (e as Error).message
      this.addLog('SYSTEM', 'Product Agent 部署配置不可用')
    }
  }

  // ---------- 数据流：轮询 Product Agent snapshot → 应用异构快照 ----------
  private async refresh(): Promise<void> {
    if (this.refreshing || !this.deploymentReady) {
      return
    }
    this.refreshing = true
    try {
      const lighting: SnapshotEnvelope = await AgentClient.getLightingSnapshot()
      this.applyLightingSnapshot(lighting)
      this.apiError = false
    } catch (e) {
      this.apiError = true
      this.addLog('SYSTEM', '获取灯光快照失败：' + (e as Error).message)
    }
    try {
      const environment: SnapshotEnvelope = await AgentClient.getEnvironmentSnapshot()
      this.applyEnvironmentSnapshot(environment)
      this.environmentError = false
    } catch (e) {
      this.environmentError = true
      this.environmentAvailability = STATUS_UNKNOWN
    }
    this.refreshing = false
  }

  private applyLightingSnapshot(envelope: SnapshotEnvelope): void {
    const snap: LightingSnapshot = envelope.snapshot as LightingSnapshot
    const dev = snap.device
    const gw = snap.gateway
    const hadSnapshot: boolean = this.lastUpdateText !== '--:--:--'
    const oldMotion: boolean = this.motionDetected
    const oldBright: boolean = this.isBright
    const oldLight: boolean = this.lightOn
    this.deviceName = dev.device_id
    this.availability = gw.availability
    this.motionDetected = dev.sensors.motion_detected
    this.isBright = dev.sensors.is_bright
    this.controlMode = dev.control_mode
    this.lightOn = dev.actuators.light.reported.power === 'ON'
    this.lastUpdateText = this.formatNow()
    if (hadSnapshot && oldMotion !== this.motionDetected) {
      this.flash('motion')
      this.addLog('STATE', 'PIR 回读变化：' + (this.motionDetected ? '有人' : '无人'))
    }
    if (hadSnapshot && oldBright !== this.isBright) {
      this.flash('bright')
      this.addLog('STATE', '明暗回读变化：' + (this.isBright ? '明亮' : '昏暗'))
    }
    if (hadSnapshot && oldLight !== this.lightOn) {
      this.flash('light')
      this.addLog('STATE', '灯状态回读：' + (this.lightOn ? '开' : '关'))
    }

    // UNKNOWN 只靠 Product Agent 的新鲜快照确认目标，不把受理或超时当作成功。
    if (this.lightCmdState === 'UNKNOWN' && this.pendingLightTarget !== null) {
      if (this.lightOn === this.pendingLightTarget) {
        this.lightCmdState = 'SUCCESS'
        this.lightCmdMsg = '已回读确认'
        this.addLog('SYSTEM', '回读确认：灯' + (this.lightOn ? '开' : '关') + '（达到目标）')
        this.pushMessage('agent', '回读确认：灯已' + (this.lightOn ? '开' : '关') + '。')
      } else {
        this.lightCmdState = 'FAILED'
        this.lightCmdMsg = '回读未达目标'
        // lightOn 已由上方的快照赋值覆盖为真实状态，即视为回滚乐观更新
        this.addLog('SYSTEM', '回读未达目标：灯实际' + (this.lightOn ? '开' : '关'))
        this.pushMessage('agent', '回读未达目标：灯实际' + (this.lightOn ? '开' : '关') + '。')
      }
      this.pendingLightTarget = null
      AgentDeployment.clearRequest()
    }
    if (this.modeCmdState === 'UNKNOWN' && this.pendingModeTarget !== null) {
      if (this.controlMode === this.pendingModeTarget) {
        this.modeCmdState = 'SUCCESS'
        this.modeCmdMsg = '已回读确认'
        this.addLog('SYSTEM', '模式回读确认：' + this.controlMode)
        this.pushMessage('agent', '回读确认：控制模式已切换为 ' + this.controlMode + '。')
      } else {
        this.modeCmdState = 'FAILED'
        this.modeCmdMsg = '回读未达目标'
        this.addLog('SYSTEM', '模式回读未达目标：实际 ' + this.controlMode)
        this.pushMessage('agent', '回读未达目标：实际模式为 ' + this.controlMode + '。')
      }
      this.pendingModeTarget = null
      AgentDeployment.clearRequest()
    }
    this.rebuildEnvMetrics()
  }

  private applyEnvironmentSnapshot(envelope: SnapshotEnvelope): void {
    const snap: EnvironmentSnapshot = envelope.snapshot as EnvironmentSnapshot
    this.environmentDeviceName = snap.device.device_id
    this.environmentAvailability = snap.gateway.availability
    this.temperatureText = snap.device.sensors.temperature.toFixed(2) + ' °C'
    this.humidityText = snap.device.sensors.humidity.toFixed(2) + ' %RH'
    this.environmentUpdateText = this.formatNow()
    this.rebuildEnvMetrics()
  }

  // ---------- 环境指标（数据驱动）：新增指标在此加一项，两行网格自动布局 ----------
  private rebuildEnvMetrics(): void {
    this.envMetrics = [
      { key: 'pir', label: 'PIR 人体', value: this.motionDetected ? '有人' : '无人',
        color: this.motionDetected ? COLOR_SUCCESS : '#9ca3af', flash: this.flashMotion,
        icon: '👤', syncing: false },
      { key: 'bright', label: '环境明暗', value: this.isBright ? '明亮' : '昏暗',
        color: this.isBright ? COLOR_WARNING : COLOR_DARK_BLUE, flash: this.flashBright,
        icon: this.isBright ? '☀️' : '🌙', syncing: false },
      { key: 'temperature', label: '温度', value: this.temperatureText,
        color: COLOR_INK, flash: false, icon: '🌡️', syncing: this.temperatureText === '--' },
      { key: 'humidity', label: '相对湿度', value: this.humidityText,
        color: COLOR_SKY, flash: false, icon: '💧', syncing: this.humidityText === '--' }
    ]
  }

  // ---------- Task 恢复、授权与轮询 ----------
  private resumeActiveTask(): void {
    if (!this.deploymentReady) {
      return
    }
    const requestId: string = AgentClient.activeRequestId()
    const deviceId: string = AgentDeployment.activeDeviceId()
    if (requestId.length === 0 && deviceId.length === 0) {
      return
    }
    if (requestId.length === 0 || deviceId.length === 0) {
      AgentDeployment.clearRequest()
      this.addLog('TASK', '拒绝恢复：本地任务缺少 request_id/device_id 身份绑定')
      return
    }
    this.pendingRequestId = requestId
    this.pendingDeviceId = deviceId
    this.pendingActionKind = 'RECOVERED'
    this.pendingAuthorizationDecision = AgentClient.authorizationDecision()
    AgentClient.getTask(requestId, deviceId)
      .then((task: TaskRecord) => {
        if (task.status === TASK_PENDING_AUTHORIZATION) {
          const detail: string = this.pendingAuthorizationDecision === null
            ? '恢复了一个待授权实体任务。'
            : '上次授权 POST 结果不确定；请只幂等重试原决定。'
          this.openAuthorization(task, detail, this.pendingAuthorizationDecision)
          return
        }
        AgentClient.awaitTask(task).then((settled: TaskRecord) => { this.handleTask(settled) })
      })
      .catch((e: Error) => {
        this.addLog('TASK', '恢复任务失败：' + e.message)
      })
  }

  private confirmAutonomous(): void {
    const rid: string = this.authRequest.requestId
    const deviceId: string = this.authRequest.deviceId
    if (rid.length === 0 || deviceId.length === 0) {
      this.failPendingAction('授权任务缺少身份绑定')
      return
    }
    const approved: boolean = this.authRequest.retryDecision === null ? true : this.authRequest.retryDecision
    this.pendingAuthorizationDecision = approved
    this.addLog('AUTH', (approved ? '授权' : '拒绝') + '决定提交：' + rid)
    this.markPendingAction('SENDING', '执行中…')
    AgentClient.authorize(rid, deviceId, approved)
      .then((task: TaskRecord) => this.settleAuthorizationResult(task))
      .then((task: TaskRecord) => { this.handleTask(task) })
      .catch((e: Error) => {
        this.failPendingAction('授权/任务查询失败')
        this.addLog('AUTH', '授权或任务恢复失败：' + e.message)
      })
  }

  private cancelAutonomous(): void {
    const rid: string = this.authRequest.requestId
    const deviceId: string = this.authRequest.deviceId
    if (rid.length === 0 || deviceId.length === 0) {
      this.failPendingAction('拒绝任务缺少身份绑定')
      return
    }
    this.pendingAuthorizationDecision = false
    this.addLog('AUTH', '已拒绝自治执行：' + rid)
    AgentClient.authorize(rid, deviceId, false)
      .then((task: TaskRecord) => this.settleAuthorizationResult(task))
      .then((task: TaskRecord) => { this.handleTask(task) })
      .catch((e: Error) => {
        this.failPendingAction('拒绝上报失败')
        this.addLog('AUTH', '拒绝上报失败：' + e.message)
      })
  }

  private settleAuthorizationResult(task: TaskRecord): Promise<TaskRecord> {
    if (task.status === TASK_PENDING_AUTHORIZATION) {
      // 授权 POST 可能未到达：立即回到同一 request_id 的授权框，不生成新请求。
      return Promise.resolve(task)
    }
    return AgentClient.awaitTask(task)
  }

  private openAuthorization(
    task: TaskRecord,
    description: string,
    retryDecision: boolean | null = null
  ): void {
    this.pendingRequestId = task.request_id
    this.pendingDeviceId = task.device_id
    this.authRequest.title = '实体动作授权'
    this.authRequest.message = description + '\nProduct Agent 状态：' + task.detail
    this.authRequest.requestId = task.request_id
    this.authRequest.deviceId = task.device_id
    this.authRequest.retryDecision = retryDecision
    this.markPendingAction('SENDING', '等待授权…')
    if (this.voiceAutoApprove && retryDecision === null) {
      // 语音唤醒免二次确认：授权的调用路径完全不变，只是把人工点击换成"本地唤醒已经发生"。
      // 重试路径仍然弹框，避免把一次不确定的授权当成永久许可。
      this.addLog('AUTH', '语音唤醒免二次确认，自动授权：' + task.request_id)
      this.confirmAutonomous()
      return
    }
    this.authDialogCtrl.open()
  }

  private handleSubmittedTask(task: TaskRecord, description: string): void {
    this.pendingRequestId = task.request_id
    this.pendingDeviceId = task.device_id
    this.pendingAuthorizationDecision = null
    if (task.status === TASK_PENDING_AUTHORIZATION) {
      this.openAuthorization(task, description, null)
      return
    }
    AgentClient.awaitTask(task).then((settled: TaskRecord) => { this.handleTask(settled) })
  }

  private handleTask(task: TaskRecord): void {
    if (this.pendingRequestId.length === 0 || this.pendingDeviceId.length === 0 ||
      task.request_id !== this.pendingRequestId || task.device_id !== this.pendingDeviceId) {
      this.failPendingAction('Task request_id/device_id 错配')
      this.addLog('TASK', '拒绝错配 TaskRecord')
      return
    }
    AgentClient.finishTask(task)
    if (task.status !== TASK_RUNNING && task.status !== TASK_PENDING_AUTHORIZATION && this.taskTimer !== -1) {
      clearTimeout(this.taskTimer)
      this.taskTimer = -1
    }
    if (task.snapshot !== null && task.snapshot.profile === 'lighting') {
      this.applyLightingSnapshot(task.snapshot)
    }
    if (task.status === TASK_SUCCESS) {
      this.markPendingAction('SUCCESS', '已执行')
      this.pendingLightTarget = null
      this.pendingModeTarget = null
      this.pendingAuthorizationDecision = null
      if (this.pendingActionKind === 'TEXT') {
        this.draftText = '' // 指令已执行，清空输入框
      }
      this.addLog('TASK', task.request_id + ' → SUCCESS')
      // 会话类回答：语义桥把 DeepSeek 的回复放在 detail 里，snapshot 为空说明没有设备动作。
      const reply: string = this.conversationalReply(task)
      if (reply.length > 0) {
        this.pushMessage('agent', reply)
      } else {
        this.pushMessage('agent', '已完成：' + (task.outcome !== null && task.outcome.length > 0 ? task.outcome : task.detail))
      }
      if (this.voiceAutoApprove) {
        // 语音发起的请求由小星念出回答：会话类直接念回复，设备动作念回读确认。
        this.speakReply(reply.length > 0 ? reply
          : (this.lightOn ? '好的，灯已经打开了。' : '好的，已经执行完成。'))
      }
      this.voiceAutoApprove = false
      this.refresh()
      return
    }
    if (task.status === TASK_UNKNOWN) {
      this.markPendingAction('UNKNOWN', '结果未知，回读确认中…')
      this.addLog('TASK', task.request_id + ' → UNKNOWN；保留同一 request_id')
      this.pushMessage('agent', '已受理，结果暂不确定，正在回读确认…')
      // 文本/模式/灯命令的 UNKNOWN 都不能臆断成败：继续以同一 request_id
      // 轮询 Agent，直到返回终态（SUCCESS/FAILED/NEEDS_INPUT）。refresh()
      // 只对灯/模式用快照回读收口；文本动作没有可比对的目标字段，
      // 只能靠任务状态轮询确认，禁止把 UNKNOWN 当成功或失败。
      if (this.pendingRequestId.length > 0 && this.pendingDeviceId.length > 0) {
        this.scheduleTaskRecovery(this.pendingRequestId, this.pendingDeviceId)
      }
      this.refresh()
      return
    }
    if (task.status === TASK_PENDING_AUTHORIZATION) {
      const retryDetail: string = this.pendingAuthorizationDecision === null
        ? '任务仍等待用户授权。'
        : '授权 POST 结果不确定；请幂等重试原决定。'
      this.openAuthorization(task, retryDetail, this.pendingAuthorizationDecision)
      this.addLog('TASK', task.request_id + ' → PENDING_AUTHORIZATION（复用原 ID）')
      return
    }
    if (task.status === TASK_RUNNING) {
      this.markPendingAction('SENDING', '任务仍在进行…')
      this.addLog('TASK', task.request_id + ' → ' + task.status)
      this.scheduleTaskRecovery(task.request_id, task.device_id)
      return
    }
    this.markPendingAction('FAILED', task.status + '：' + task.detail)
    this.pendingLightTarget = null
    this.pendingModeTarget = null
    this.pendingAuthorizationDecision = null
    this.addLog('TASK', task.request_id + ' → ' + task.status + ' ' + task.detail)
    if (task.status === TASK_DENIED) {
      this.pushMessage('agent', '已拒绝执行该请求（未获得授权）。')
      this.speakReply('好的，已取消。')
    } else if (task.status === TASK_NEEDS_INPUT) {
      this.pushMessage('agent', '需要补充信息：' + task.detail + '。请换一种说法重新描述。')
      promptAction.showToast({ message: 'Agent 需要补充信息：' + task.detail, duration: 2500 })
      // 指令没说清或被判为超出能力：让小星用语音如实回一句，用户不用盯着屏幕。
      const detail: string = task.detail.trim()
      this.speakReply(this.looksSpeakable(detail) ? detail
        : '抱歉，我没听清或者这件事我还做不到。可以说「把灯打开」或者「屋里有点暗」。')
    } else {
      this.pushMessage('agent', '执行失败：' + task.status + ' ' + task.detail)
      this.speakReply('抱歉，执行没有成功。')
    }
    this.voiceAutoApprove = false
  }

  // 小星的语音回复：文本由电脑侧 SIS RTTS 合成，经同一条 relay 回传 PCM 播放。
  private speakReply(text: string): void {
    const session: RelayVoiceSession | null = this.voiceSession
    if (session === null || !session.isOpen()) {
      return
    }
    this.addLog('VOICE', 'TTS · ' + text)
    session.speak(text)
  }

  // 会话类回答：语义桥把 DeepSeek 的回复放在 detail 里，snapshot 为空说明这次没有设备动作。
  // 设备动作的 detail 是「Planner, Tool and readback completed」这类工程描述，不能念给用户。
  private conversationalReply(task: TaskRecord): string {
    if (task.snapshot !== null) {
      return ''
    }
    const detail: string = task.detail.trim()
    if (detail.length === 0) {
      return ''
    }
    if (detail === 'Planner, Tool and readback completed' || detail === 'authorization required') {
      return ''
    }
    return this.looksSpeakable(detail) ? detail : ''
  }

  // 只有中文自然语言才适合直接念出来：英文技术串（如 Agent 的能力边界说明）不念。
  private looksSpeakable(text: string): boolean {
    return /[\u4e00-\u9fff]/.test(text)
  }

  private scheduleTaskRecovery(requestId: string, deviceId: string): void {
    if (!this.pageActive) {
      return
    }
    // A task that never settles must not lock the request entry for ever: the
    // in-flight guard would then reject every later voice command, the state
    // machine would enter ERROR and the wake word would stop working.
    this.taskRecoveryAttempts += 1
    if (this.taskRecoveryAttempts > MAX_TASK_RECOVERY_ATTEMPTS) {
      this.addLog('TASK', requestId + ' → 长时间无终态，释放请求入口')
      this.pushMessage('agent', '这次请求没能确认结果，已经放开，可以重新说一次。')
      this.taskRecoveryAttempts = 0
      this.pendingRequestId = ''
      this.pendingDeviceId = ''
      this.pendingLightTarget = null
      this.pendingModeTarget = null
      this.pendingAuthorizationDecision = null
      this.voiceAutoApprove = false
      this.markPendingAction('FAILED', '长时间未确认，已释放')
      return
    }
    if (this.taskTimer !== -1) {
      clearTimeout(this.taskTimer)
    }
    this.taskTimer = setTimeout(() => {
      this.taskTimer = -1
      AgentClient.getTask(requestId, deviceId)
        .then((task: TaskRecord) => AgentClient.awaitTask(task))
        .then((task: TaskRecord) => { this.handleTask(task) })
        .catch((e: Error) => {
          this.addLog('TASK', '轮询任务失败，保留 request_id：' + e.message)
          if (this.pageActive) {
            this.scheduleTaskRecovery(requestId, deviceId)
          }
        })
    }, POLL_INTERVAL_MS)
  }

  private markPendingAction(state: string, message: string): void {
    if (this.pendingActionKind === 'LIGHT') {
      this.lightCmdState = state
      this.lightCmdMsg = message
    } else if (this.pendingActionKind === 'MODE') {
      this.modeCmdState = state
      this.modeCmdMsg = message
    } else if (this.pendingActionKind === 'TEXT') {
      this.textCmdState = state
      this.textCmdMsg = message
    }
  }

  private failPendingAction(message: string): void {
    this.markPendingAction('FAILED', message)
    if (this.pendingActionKind === 'LIGHT') {
      this.lightOn = this.pendingLightPrevious
      this.pendingLightTarget = null
    } else if (this.pendingActionKind === 'MODE') {
      this.controlMode = this.pendingModePrevious
      this.pendingModeTarget = null
    } else if (this.pendingActionKind === 'TEXT') {
      // 文本请求失败：保留输入内容供用户修改重试，不做乐观回滚。
    }
  }

  // ---------- 用户操作：自然语言请求 → Product Agent → 授权 → Task ----------
  private toggleLight(target: boolean): void {
    if (!this.canOperate()) {
      return
    }
    if (this.lightCmdState === 'SENDING' || this.lightCmdState === 'UNKNOWN' ||
      this.modeCmdState === 'SENDING' || this.modeCmdState === 'UNKNOWN') {
      return
    }
    this.pendingActionKind = 'LIGHT'
    this.pendingLightPrevious = this.lightOn
    this.lightOn = this.pendingLightPrevious
    this.pendingLightTarget = target
    this.lightCmdState = 'SENDING'
    this.lightCmdMsg = '提交请求…'
    const text: string = target ? '开灯' : '关灯'
    this.addLog('REQUEST', text + ' → Product Agent')
    this.pushMessage('user', text)
    AgentClient.submitRequest(AgentClient.lightingDeviceId, text)
      .then((task: TaskRecord) => { this.handleSubmittedTask(task, '请求 Product Agent：' + text) })
      .catch((e: Error) => {
        this.failPendingAction('请求失败')
        this.addLog('REQUEST', '提交失败：' + e.message)
      })
  }

  private requestModeSwitch(mode: string): void {
    if (mode === this.controlMode || !this.canOperate() || this.lightCmdState === 'SENDING' ||
      this.lightCmdState === 'UNKNOWN' || this.modeCmdState === 'SENDING' || this.modeCmdState === 'UNKNOWN') {
      return
    }
    this.pendingActionKind = 'MODE'
    this.pendingModePrevious = this.controlMode
    this.pendingModeTarget = mode
    this.modeCmdState = 'SENDING'
    this.modeCmdMsg = '提交请求…'
    const text: string = '将灯光控制模式切换为 ' + mode
    this.addLog('REQUEST', text + ' → Product Agent')
    this.pushMessage('user', text)
    AgentClient.submitRequest(AgentClient.lightingDeviceId, text)
      .then((task: TaskRecord) => { this.handleSubmittedTask(task, '请求 Product Agent：' + text) })
      .catch((e: Error) => {
        this.failPendingAction('请求失败')
        this.addLog('REQUEST', '提交失败：' + e.message)
      })
  }

  // ---------- 用户操作：自由文本自然语言 → Product Agent（对话输入）----------
  private sendTextRequest(): void {
    const text: string = this.draftText.trim()
    if (text.length === 0) {
      return
    }
    if (!this.canOperate()) {
      return
    }
    if (this.textCmdState === 'SENDING' || this.textCmdState === 'UNKNOWN' ||
      this.lightCmdState === 'SENDING' || this.lightCmdState === 'UNKNOWN' ||
      this.modeCmdState === 'SENDING' || this.modeCmdState === 'UNKNOWN') {
      return
    }
    this.pendingActionKind = 'TEXT'
    this.textCmdState = 'SENDING'
    this.textCmdMsg = '提交请求…'
    this.addLog('REQUEST', text + ' → Product Agent')
    this.pushMessage('user', text)
    AgentClient.submitRequest(AgentClient.lightingDeviceId, text)
      .then((task: TaskRecord) => { this.handleSubmittedTask(task, '请求 Product Agent：' + text) })
      .catch((e: Error) => {
        this.failPendingAction('请求失败')
        this.addLog('REQUEST', '提交失败：' + e.message)
      })
  }

  // ---------- 语音链路：部署配置、控制器与文本入口 ----------
  // relay 地址与局域网令牌只来自受控部署注入；缺配置时语音整体不可用并显示原因，
  // 不影响既有键盘输入与设备控制链路。
  private configureVoice(): void {
    try {
      const config: VoiceDeploymentConfig = VoiceDeployment.load()
      const context: common.Context = getContext(this) as common.Context
      const session: RelayVoiceSession = new RelayVoiceSession(context)
      this.voiceSession = session
      session.setNoticeHandler((detail: string) => { this.onVoiceNotice(detail) })
      this.voiceController = new VoiceController(
        new RelayWakeWordDetector(session),
        new RelayCommandRecognizer(session),
        new DelegatingVoiceCommandDispatcher((text: string) => this.submitVoiceText(text)),
        new CallbackVoiceStateSink((state: VoiceState, detail: string) => { this.onVoiceState(state, detail) })
      )
      this.voiceConfigError = ''
      this.voiceDetail = '端侧唤醒已就绪，请说「小星小星」'
      if (!config.manualWakeEnabled) {
        this.addLog('VOICE', '部署配置关闭了手动唤醒兜底')
      }
    } catch (error) {
      this.voiceConfigError = (error as Error).message
      this.voiceController = null
      this.voiceSession = null
    }
  }

  private startVoiceListening(): void {
    if (this.voiceController === null) {
      promptAction.showToast({ message: '语音未配置：' + this.voiceConfigError, duration: 2500 })
      return
    }
    this.voiceTranscript = ''
    this.voiceController.start()
  }

  private stopVoiceListening(): void {
    if (this.voiceController === null) {
      return
    }
    this.voiceController.stop()
    const session: RelayVoiceSession | null = this.voiceSession
    if (session !== null) {
      session.close()
    }
  }

  // 云端自愈类通知：relay 已经退回等待唤醒词，平板只需回到同一个状态，不进错误态。
  private onVoiceNotice(detail: string): void {
    this.addLog('VOICE', 'NOTICE · ' + detail)
    const controller: VoiceController | null = this.voiceController
    if (controller === null) {
      return
    }
    if (this.voiceState !== VoiceState.IDLE && this.voiceState !== VoiceState.LISTENING_WAKEWORD) {
      // 回到"等「小星」"，用户不必再点一次；说「小星小星」即可继续。
      controller.start()
      this.voiceDetail = '刚才没听清指令，继续等「小星」'
    }
  }

  private onVoiceState(state: VoiceState, detail: string): void {
    this.voiceState = state
    this.voiceDetail = detail
    if (state === VoiceState.RECOGNIZING) {
      this.voiceTranscript = detail
    }
    this.addLog('VOICE', state + ' · ' + detail)
  }

  private voiceStateLabel(): string {
    if (this.voiceState === VoiceState.LISTENING_WAKEWORD) { return '等「小星」' }
    if (this.voiceState === VoiceState.AWAKE) { return '已唤醒' }
    if (this.voiceState === VoiceState.LISTENING_COMMAND) { return '正在识别指令' }
    if (this.voiceState === VoiceState.RECOGNIZING) { return '正在理解' }
    if (this.voiceState === VoiceState.DISPATCHING) { return '正在执行' }
    if (this.voiceState === VoiceState.ERROR) { return '异常' }
    return '空闲'
  }

  private voiceStateColor(): string {
    if (this.voiceState === VoiceState.ERROR) { return COLOR_DANGER }
    if (this.voiceState === VoiceState.IDLE) { return '#8a94a6' }
    return COLOR_SUCCESS
  }

  // 语音最终文本与键盘输入共用同一条 Product Agent 请求入口，不新增 Voice Agent，
  // 也不在语音模块里绕过授权、任务与回读验证。
  private submitVoiceText(text: string): Promise<void> {
    const normalized: string = text.trim()
    if (normalized.length === 0) {
      return Promise.reject(new Error('语音文本为空'))
    }
    if (!this.canOperate()) {
      return Promise.reject(new Error('当前设备状态不允许提交控制请求'))
    }
    if (this.textCmdState === 'SENDING' || this.textCmdState === 'UNKNOWN' ||
      this.lightCmdState === 'SENDING' || this.lightCmdState === 'UNKNOWN' ||
      this.modeCmdState === 'SENDING' || this.modeCmdState === 'UNKNOWN') {
      return Promise.reject(new Error('已有请求正在进行中'))
    }
    this.pendingActionKind = 'TEXT'
    // 语音唤醒后的动作免二次确认：本地唤醒已经承担了"用户确实要执行"这一步。
    this.voiceAutoApprove = true
    this.taskRecoveryAttempts = 0
    this.textCmdState = 'SENDING'
    this.textCmdMsg = '语音提交…'
    this.addLog('VOICE', normalized + ' → Product Agent')
    this.pushMessage('user', normalized)
    return AgentClient.submitRequest(AgentClient.lightingDeviceId, normalized)
      .then((task: TaskRecord) => {
        this.handleSubmittedTask(task, '语音请求 Product Agent：' + normalized)
      })
      .catch((error: Error) => {
        this.failPendingAction('语音请求失败')
        this.addLog('VOICE', '提交失败：' + error.message)
        throw error
      })
  }

  // ---------- 操作前置检查：STALE/OFFLINE 禁止控制（契约 §5）----------
  private canOperate(): boolean {
    if (!this.deploymentReady) {
      promptAction.showToast({ message: 'Product Agent 部署配置未就绪', duration: 2000 })
      return false
    }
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

  // ---------- 对话消息 ----------
  private pushMessage(role: string, text: string): void {
    const item: ChatMessage = { role: role, text: text, time: this.formatNow() }
    const next: ChatMessage[] = this.messages.concat(item)
    this.messages = next.length > 60 ? next.slice(next.length - 60) : next
    // 新消息后滚动到底部（等一帧确保布局完成）
    if (this.pageActive) {
      setTimeout(() => { this.msgScroller.scrollEdge(Edge.Bottom) }, 120)
    }
  }

  // ---------- 工具 ----------
  private formatNow(): string {
    const d = new Date()
    return this.pad(d.getHours()) + ':' + this.pad(d.getMinutes()) + ':' + this.pad(d.getSeconds())
  }

  private pad(n: number): string {
    return n < 10 ? '0' + n.toString() : n.toString()
  }

  private statusText(): string {
    return this.availabilityText(this.availability)
  }

  private statusColor(): string {
    return this.availabilityColor(this.availability)
  }

  private availabilityText(value: string): string {
    if (value === STATUS_ONLINE) {
      return '在线'
    }
    if (value === STATUS_STALE) {
      return '陈旧'
    }
    if (value === STATUS_OFFLINE) {
      return '离线'
    }
    return '未知'
  }

  private availabilityColor(value: string): string {
    if (value === STATUS_ONLINE) {
      return COLOR_SUCCESS
    }
    if (value === STATUS_STALE) {
      return '#f0a020'
    }
    if (value === STATUS_OFFLINE) {
      return COLOR_DANGER
    }
    return '#8a94a6'
  }

  // -------------------------------------------------------------------------
  // UI 构建
  // -------------------------------------------------------------------------
  build() {
    Column() {
      if (this.currentView === 'chat') {
        // 对话界面：自由文本对话 + 事件日志
        this.ChatView()
      } else if (this.currentView === 'env') {
        // 环境状态界面：有人无人 / 环境亮暗 / 温湿度
        this.EnvView()
      } else if (this.currentView === 'services') {
        Column({ space: 12 }) {
          this.NavBar('服务任务')
          ServicePanel({ demoMode: this.demoMode }).layoutWeight(1)
        }.width('100%').height('100%').padding(16)
      } else {
        // 首页：状态栏 + 功能入口按钮（对话 / 环境）+ 灯光控制
        this.HomeView()
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor('#f5f7fb')
  }

  // -------------------------------------------------------------------------
  // 首页：状态栏 / 入口按钮 / 灯控卡按相同权重均匀分摊整页高度
  // -------------------------------------------------------------------------
  @Builder
  HomeView() {
    Column({ space: 16 }) {
      Column() { this.HeaderBar(true) }
        .width('100%')
        .layoutWeight(1)

      this.BannerArea()
      this.DemoRow()

      // 功能入口：对话 / 环境（点击进入对应子界面）
      Row({ space: 16 }) {
        this.EntryButton('对话', '点击进入对话界面', '自然语言指令 · 开灯 / 关灯 / 模式切换', COLOR_PRIMARY, 'chat')
        this.EntryButton('环境', '点击查看环境状态', '有人无人 · 环境亮暗 · 温湿度', '#0d9488', 'env')
      }
      .width('100%')
      .layoutWeight(1)

      Button('服务任务 · 创建、跨端查询与确认')
        .width('100%').height(42).backgroundColor('#eff6ff').fontColor(COLOR_PRIMARY)
        .onClick(() => { this.currentView = 'services' })

      Column() { this.ControlCard(true) }
        .width('100%')
        .layoutWeight(1)

      this.ExecutingIndicator()

      // 诚实性声明（ARCHITECTURE.md：界面状态必须来自真实回读）
      Text('状态来自 Product Agent 回读；请求受理 ≠ 实体闭环验证')
        .fontSize(13)
        .fontColor('#a5aebc')
        .width('100%')
        .textAlign(TextAlign.Center)
    }
    .width('100%')
    .height('100%')
    .padding({ left: 16, right: 16, top: 16, bottom: 16 })
  }

  // -------------------------------------------------------------------------
  // 对话界面：消息气泡流（用户右侧蓝色 / Agent 左侧白色）+ 底部输入栏
  // -------------------------------------------------------------------------
  @Builder
  ChatView() {
    Column({ space: 12 }) {
      this.NavBar('对话', true)

      // 消息区：类聊天界面，可滚动（List 从顶部排列）
      List({ space: 12, scroller: this.msgScroller }) {
        ForEach(this.messages, (msg: ChatMessage) => {
          ListItem() { this.MessageBubble(msg) }
        }, (msg: ChatMessage, index: number) => msg.time + '-' + msg.role + '-' + index.toString())

        // 执行中的“正在输入/执行”气泡
        if (this.textCmdState === 'SENDING' || this.lightCmdState === 'SENDING' ||
          this.modeCmdState === 'SENDING' || this.textCmdState === 'UNKNOWN') {
          ListItem() {
            Column() {
              Text('正在执行…')
                .fontSize(17)
                .fontColor('#8a94a6')
                .padding({ left: 16, right: 16, top: 10, bottom: 10 })
                .backgroundColor('#ffffff')
                .borderRadius(16)
                .shadow({ radius: 6, color: 'rgba(15,23,42,0.06)', offsetX: 0, offsetY: 2 })
            }
            .width('100%')
            .alignItems(HorizontalAlign.Start)
          }
        }
      }
      .layoutWeight(1)
      .width('100%')
      .scrollBar(BarState.Auto)

      // 事件日志（导航栏“日志”按钮切换显示）
      if (this.showLog) {
        Column() { this.LogCard() }
          .width('100%')
      }

      // 语音卡片（小星）：只有本地唤醒后才会打开麦克风
      this.VoiceCard()

      // 底部输入栏
      this.TextInputCard()

      Text('状态来自 Product Agent 回读；请求受理 ≠ 实体闭环验证')
        .fontSize(13)
        .fontColor('#a5aebc')
        .width('100%')
        .textAlign(TextAlign.Center)
    }
    .width('100%')
    .height('100%')
    .padding({ left: 14, right: 14, top: 14, bottom: 14 })
  }

  // -------------------------------------------------------------------------
  // 环境状态界面：传感器图标卡（👤☀️🌡️💧）+ 24h 迷你趋势
  // -------------------------------------------------------------------------
  @Builder
  EnvView() {
    Column({ space: 10 }) {
      this.NavBar('环境状态')

      // 环境页刷新状态行：每 3 秒轮询回读 env_node_01 快照后更新时间戳。
      Row({ space: 8 }) {
        Circle()
          .width(8)
          .height(8)
          .fill(this.availabilityColor(this.environmentAvailability))
        Text(this.availabilityText(this.environmentAvailability) + ' · ' +
          this.environmentDeviceName + ' · 每 3 秒自动刷新')
          .fontSize(14)
          .fontColor('#8a94a6')
        Blank()
        Text('最后更新 ' + this.environmentUpdateText)
          .fontSize(14)
          .fontWeight(FontWeight.Medium)
          .fontColor('#263042')
      }
      .width('100%')
      .padding({ left: 4, right: 4, bottom: 2 })

      // 2x2 传感器卡片网格（占满剩余高度）。静态渲染 + @State 派生，
      // 绕开 ForEach 固定 key 的数组缓存，保证每 3 秒轮询刷新可见。
      Grid() {
        GridItem() {
          Column() { this.EnvMetricCard('pir') }
            .width('100%')
            .height('100%')
        }
        GridItem() {
          Column() { this.EnvMetricCard('bright') }
            .width('100%')
            .height('100%')
        }
        GridItem() {
          Column() { this.EnvMetricCard('temperature') }
            .width('100%')
            .height('100%')
        }
        GridItem() {
          Column() { this.EnvMetricCard('humidity') }
            .width('100%')
            .height('100%')
        }
      }
      .columnsTemplate('1fr 1fr')
      .rowsTemplate('1fr 1fr')
      .columnsGap(12)
      .rowsGap(12)
      .layoutWeight(1)
      .width('100%')
      .padding(2)

      // 24h 趋势总览（Canvas 迷你折线图，演示数据）
      this.TrendCard()

      Text('状态来自 Product Agent 回读；请求受理 ≠ 实体闭环验证')
        .fontSize(13)
        .fontColor('#a5aebc')
        .width('100%')
        .textAlign(TextAlign.Center)
    }
    .width('100%')
    .height('100%')
    .padding({ left: 14, right: 14, top: 14, bottom: 14 })
  }

  // ---------- 24h 趋势总览（Canvas 迷你折线图，演示数据）----------
  @Builder
  TrendCard() {
    Column() {
      Row() {
        Text('24 小时趋势')
          .fontSize(17)
          .fontWeight(FontWeight.Medium)
          .fontColor('#4b5563')
        Blank()
        Text('演示曲线 · 缓存区间')
          .fontSize(13)
          .fontColor('#9ca3af')
      }
      .width('100%')

      Row({ space: 14 }) {
        Column({ space: 4 }) {
          Row() {
            Text('🌡️ 温度')
              .fontSize(14)
              .fontColor('#6b7280')
            Blank()
            Text('22.1 → 24.6 °C')
              .fontSize(14)
              .fontWeight(FontWeight.Medium)
              .fontColor('#374151')
          }
          .width('100%')
          Canvas(this.trendCtxTemp)
            .width('100%')
            .height(44)
            .onReady(() => { this.drawSpark(this.trendCtxTemp, DEMO_TEMP_24H, '#f59e0b') })
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Start)

        Column({ space: 4 }) {
          Row() {
            Text('💧 湿度')
              .fontSize(14)
              .fontColor('#6b7280')
            Blank()
            Text('54 → 55 %')
              .fontSize(14)
              .fontWeight(FontWeight.Medium)
              .fontColor('#374151')
          }
          .width('100%')
          Canvas(this.trendCtxHumi)
            .width('100%')
            .height(44)
            .onReady(() => { this.drawSpark(this.trendCtxHumi, DEMO_HUMI_24H, '#38bdf8') })
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Start)
      }
      .width('100%')
    }
    .width('100%')
    .padding(14)
    .backgroundColor(Color.White)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.05)', offsetX: 0, offsetY: 3 })
  }

  // ---------- 子界面顶部导航栏（返回首页；showLogToggle 时右侧显示“日志”开关）----------
  @Builder
  NavBar(title: string, showLogToggle: boolean = false) {
    Row({ space: 10 }) {
      Button('返回')
        .fontSize(16)
        .height(36)
        .padding({ left: 16, right: 16 })
        .backgroundColor('#eef2f7')
        .fontColor('#5b6b84')
        .borderRadius(999)
        .stateEffect(true)
        .onClick(() => { this.currentView = 'home' })
      Text(title)
        .fontSize(22)
        .fontWeight(FontWeight.Bold)
        .fontColor(COLOR_INK)
      Blank()
      if (showLogToggle) {
        Button(this.showLog ? '隐藏日志' : '事件日志')
          .fontSize(15)
          .height(36)
          .padding({ left: 14, right: 14 })
          .backgroundColor(this.showLog ? COLOR_PRIMARY : '#eef2f7')
          .fontColor(this.showLog ? Color.White : '#5b6b84')
          .borderRadius(999)
          .stateEffect(true)
          .onClick(() => { this.showLog = !this.showLog })
      }
    }
    .width('100%')
    .padding({ left: 4, right: 4 })
  }

  // ---------- 首页功能入口按钮（对话 / 环境）----------
  @Builder
  EntryButton(title: string, subtitle: string, desc: string, color: string, target: string) {
    Button({ type: ButtonType.Normal, stateEffect: true }) {
      Column({ space: 10 }) {
        Text(title)
          .fontSize(30)
          .fontWeight(FontWeight.Bold)
          .fontColor(Color.White)
        Text(subtitle)
          .fontSize(18)
          .fontColor('rgba(255,255,255,0.92)')
        Text(desc)
          .fontSize(15)
          .fontColor('rgba(255,255,255,0.78)')
          .maxLines(2)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
      }
      .alignItems(HorizontalAlign.Start)
      .justifyContent(FlexAlign.Center)
      .width('100%')
      .height('100%')
    }
    .layoutWeight(1)
    .height('100%')
    .padding(20)
    .backgroundColor(color)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.10)', offsetX: 0, offsetY: 3 })
    .onClick(() => { this.currentView = target })
  }

  // ---------- 对话消息气泡（user 右侧蓝色 / agent 左侧白色）----------
  @Builder
  MessageBubble(msg: ChatMessage) {
    Column({ space: 4 }) {
      Row() {
        if (msg.role === 'user') {
          Blank()
          this.BubbleBody(msg)
        } else {
          this.BubbleBody(msg)
          Blank()
        }
      }
      .width('100%')
      .alignItems(VerticalAlign.Top)

      Row() {
        if (msg.role === 'user') {
          Blank()
          Text(msg.time)
            .fontSize(12)
            .fontColor('#a5aebc')
        } else {
          Text(msg.time)
            .fontSize(12)
            .fontColor('#a5aebc')
          Blank()
        }
      }
      .width('100%')
    }
    .width('100%')
  }

  @Builder
  BubbleBody(msg: ChatMessage) {
    Column({ space: 4 }) {
      if (msg.role !== 'user') {
        Text('Product Agent')
          .fontSize(13)
          .fontColor(COLOR_PRIMARY)
      }
      Text(msg.text)
        .fontSize(18)
        .fontColor(msg.role === 'user' ? Color.White : '#263042')
        .lineHeight(26)
    }
    .alignItems(HorizontalAlign.Start)
    .padding({ left: 16, right: 16, top: 12, bottom: 12 })
    .backgroundColor(msg.role === 'user' ? COLOR_PRIMARY : '#ffffff')
    .borderRadius(16)
    .constraintSize({ maxWidth: '78%' })
    .shadow({ radius: 6, color: 'rgba(15,23,42,0.06)', offsetX: 0, offsetY: 2 })
  }

  // ---------- 环境指标卡片（图标 + 大号数值；"--" 时展示"正在同步…"）----------
  // 全部内容（label/icon/value/color/flash）直接读组件 @State 派生，
  // 不经 ForEach 数组缓存，保证每 3 秒轮询刷新可见。
  @Builder
  EnvMetricCard(key: string) {
    Column({ space: 8 }) {
      Row() {
        Text(this.envMetricLabel(key))
          .fontSize(14)
          .fontColor('#9ca3af')
        Blank()
        Text(this.envMetricIcon(key))
          .fontSize(22)
      }
      .width('100%')

      if (this.envMetricSyncing(key)) {
        // 数据为 "--"：展示"正在同步…"
        Row({ space: 6 }) {
          LoadingProgress()
            .width(14)
            .height(14)
            .color(COLOR_SKY)
          Text('正在同步…')
            .fontSize(17)
            .fontColor('#9ca3af')
        }
        .width('100%')
      } else {
        Text(this.envMetricValue(key))
          .fontSize(key === 'temperature' || key === 'humidity' ? 36 : 30)
          .fontWeight(FontWeight.Bold)
          .fontColor(this.envMetricColor(key))
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
      }

      // 温度/湿度：24h 迷你趋势
      if (key === 'temperature') {
        Canvas(this.sparkCtxTemp)
          .width('100%')
          .height(32)
          .onReady(() => { this.drawSpark(this.sparkCtxTemp, DEMO_TEMP_24H, '#f59e0b') })
      } else if (key === 'humidity') {
        Canvas(this.sparkCtxHumi)
          .width('100%')
          .height(32)
          .onReady(() => { this.drawSpark(this.sparkCtxHumi, DEMO_HUMI_24H, '#38bdf8') })
      }
    }
    .width('100%')
    .height('100%')
    .alignItems(HorizontalAlign.Start)
    .justifyContent(FlexAlign.Center)
    .padding(16)
    .backgroundColor(this.envMetricFlash(key) ? '#fef6e7' : Color.White)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.05)', offsetX: 0, offsetY: 3 })
    .animation({ duration: 200, curve: Curve.EaseOut })
  }

  // 环境指标当前值：直接读 @State（轮询更新即触发 Text 重绘）。
  private envMetricValue(key: string): string {
    if (key === 'pir') {
      return this.motionDetected ? '有人' : '无人'
    }
    if (key === 'bright') {
      return this.isBright ? '明亮' : '昏暗'
    }
    if (key === 'temperature') {
      return this.temperatureText
    }
    if (key === 'humidity') {
      return this.humidityText
    }
    return ''
  }

  // 环境指标标签（静态展示文案）。
  private envMetricLabel(key: string): string {
    if (key === 'pir') {
      return 'PIR 人体'
    }
    if (key === 'bright') {
      return '环境明暗'
    }
    if (key === 'temperature') {
      return '温度'
    }
    if (key === 'humidity') {
      return '相对湿度'
    }
    return ''
  }

  // 环境指标图标（随状态变化的：明暗 ☀️/🌙）。
  private envMetricIcon(key: string): string {
    if (key === 'pir') {
      return '👤'
    }
    if (key === 'bright') {
      return this.isBright ? '☀️' : '🌙'
    }
    if (key === 'temperature') {
      return '🌡️'
    }
    if (key === 'humidity') {
      return '💧'
    }
    return ''
  }

  // 环境指标强调色（随状态变化：PIR 有人/无人、明暗）。
  private envMetricColor(key: string): string {
    if (key === 'pir') {
      return this.motionDetected ? COLOR_SUCCESS : '#9ca3af'
    }
    if (key === 'bright') {
      return this.isBright ? COLOR_WARNING : COLOR_DARK_BLUE
    }
    if (key === 'temperature') {
      return COLOR_INK
    }
    if (key === 'humidity') {
      return COLOR_SKY
    }
    return COLOR_INK
  }

  // 环境指标闪烁（事件到达时卡片高亮）。
  private envMetricFlash(key: string): boolean {
    if (key === 'pir') {
      return this.flashMotion
    }
    if (key === 'bright') {
      return this.flashBright
    }
    return false
  }

  // 环境指标同步中状态：温度/湿度未就绪（"--"）时展示 Loading。
  private envMetricSyncing(key: string): boolean {
    if (key === 'temperature') {
      return this.temperatureText === '--'
    }
    if (key === 'humidity') {
      return this.humidityText === '--'
    }
    return false
  }

  // ---------- Canvas 迷你折线图绘制（渐变面积 + 折线）----------
  private drawSpark(ctx: CanvasRenderingContext2D, data: number[], strokeColor: string): void {
    const w: number = ctx.width
    const h: number = ctx.height
    ctx.clearRect(0, 0, w, h)
    if (data.length < 2) {
      return
    }
    let min: number = data[0]
    let max: number = data[0]
    for (const v of data) {
      if (v < min) { min = v }
      if (v > max) { max = v }
    }
    const range: number = (max - min) > 0 ? (max - min) : 1
    const padX: number = 4
    const padY: number = 4
    const stepX: number = (w - padX * 2) / (data.length - 1)
    // 面积填充
    const grad: CanvasGradient = ctx.createLinearGradient(0, 0, 0, h)
    grad.addColorStop(0, strokeColor + '55')
    grad.addColorStop(1, strokeColor + '00')
    ctx.beginPath()
    ctx.moveTo(padX, h - padY)
    for (let i = 0; i < data.length; i++) {
      const x: number = padX + i * stepX
      const y: number = h - padY - ((data[i] - min) / range) * (h - padY * 2)
      ctx.lineTo(x, y)
    }
    ctx.lineTo(w - padX, h - padY)
    ctx.closePath()
    ctx.fillStyle = grad
    ctx.fill()
    // 折线
    ctx.beginPath()
    for (let i = 0; i < data.length; i++) {
      const x: number = padX + i * stepX
      const y: number = h - padY - ((data[i] - min) / range) * (h - padY * 2)
      if (i === 0) {
        ctx.moveTo(x, y)
      } else {
        ctx.lineTo(x, y)
      }
    }
    ctx.strokeStyle = strokeColor
    ctx.lineWidth = 1.8
    ctx.stroke()
  }

  // ---------- 执行中指示 ----------
  @Builder
  ExecutingIndicator() {
    if (this.lightCmdState === 'SENDING' || this.modeCmdState === 'SENDING' ||
      this.textCmdState === 'SENDING') {
      Row({ space: 8 }) {
        LoadingProgress()
          .width(18)
          .height(18)
          .color(COLOR_PRIMARY)
        Text('执行中…')
          .fontSize(16)
          .fontColor(COLOR_PRIMARY)
      }
      .width('100%')
      .justifyContent(FlexAlign.Center)
      .padding(6)
    }
  }

  // ---------- 错误提示横幅（离线红色 / 陈旧黄色）----------
  @Builder
  BannerArea() {
    if (this.apiError || this.availability === STATUS_OFFLINE) {
      Row() {
        Text('设备离线 / 无法连接 Agent —— 控制操作不可用')
          .fontSize(16)
          .fontColor(Color.White)
      }
      .width('100%')
      .padding({ top: 8, bottom: 8, left: 12, right: 12 })
      .backgroundColor(COLOR_DANGER)
      .borderRadius(8)
    } else if (this.availability === STATUS_STALE) {
      Row() {
        Text('状态陈旧（超过 ' + (STALE_AGE_MS / 1000).toString() + ' 秒未更新）—— 控制操作受限')
          .fontSize(16)
          .fontColor('#5c3d00')
      }
      .width('100%')
      .padding({ top: 8, bottom: 8, left: 12, right: 12 })
      .backgroundColor('#ffe9a8')
      .borderRadius(8)
    }
  }

  // ---------- 演示模式行 ----------
  @Builder
  DemoRow() {
    Row() {
      Text('演示模式').fontSize(15).fontColor('#8a63d2')
      Blank()
      Toggle({ type: ToggleType.Switch, isOn: this.demoMode })
        .selectedColor('#8a63d2')
        .onChange((on: boolean) => {
          this.demoMode = on
          this.configureClient(on)
          this.refresh()
          this.addLog('SYSTEM', on ? '已切换到演示模式（本地模拟，不代表实体闭环）' : '已切换到真实 Agent 接口')
        })
    }
    .width('100%')
    .padding({ left: 12, right: 12 })
    if (this.demoMode) {
      Row() {
        Text('演示模式：数据为本地模拟，不代表实体闭环').fontSize(14).fontColor('#8a63d2')
        Blank()
        Button('模拟事件')
          .fontSize(15)
          .height(28)
          .backgroundColor('#8a63d2')
          .onClick(() => {
            DemoAgent.get().simulateMotionEvent()
            this.refresh()
          })
      }
      .width('100%')
    }
  }

  // ---------- 事件日志行（LogCard 与仪表盘共用）----------
  @Builder
  LogRows() {
    if (this.logs.length === 0) {
      Text('暂无事件记录')
        .fontSize(15)
        .fontColor('#c3cad6')
        .width('100%')
        .textAlign(TextAlign.Center)
        .padding({ top: 16, bottom: 16 })
    } else {
      ForEach(this.logs, (item: EventLogItem) => {
        Row() {
          Text(item.time)
            .fontSize(16)
            .fontColor('#8a94a6')
            .width(72)
          Text(item.kind)
            .fontSize(16)
            .fontColor(COLOR_PRIMARY)
            .width(88)
          Text(item.content)
            .fontSize(17)
            .fontColor('#263042')
            .layoutWeight(1)
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
        }
        .width('100%')
        .padding({ top: 5, bottom: 5 })
      }, (item: EventLogItem, index: number) => item.time + '-' + item.kind + '-' + index.toString())
    }
  }

  // ---------- 子组件 ----------
  // 状态胶囊底色（大厂风格：浅色底 + 同色系文字/圆点）
  private statusPillBg(): string {
    if (this.availability === STATUS_ONLINE) {
      return '#e6f7ef'
    }
    if (this.availability === STATUS_STALE) {
      return '#fef3e2'
    }
    if (this.availability === STATUS_OFFLINE) {
      return '#fdeaea'
    }
    return '#f1f5f9'
  }

  @Builder
  HeaderBar(fillHeight: boolean = false) {
    Row() {
      Column() {
        Text(this.deviceName)
          .fontSize(24)
          .fontWeight(FontWeight.Bold)
          .fontColor(COLOR_INK)
        Row({ space: 6 }) {
          Circle()
            .width(8)
            .height(8)
            .fill(this.statusColor())
          Text(this.statusText())
            .fontSize(15)
            .fontWeight(FontWeight.Medium)
            .fontColor(this.statusColor())
        }
        .padding({ left: 10, right: 10, top: 4, bottom: 4 })
        .backgroundColor(this.statusPillBg())
        .borderRadius(999)
        .margin({ top: 8 })
      }
      .alignItems(HorizontalAlign.Start)

      Blank()

      Row({ space: 14 }) {
        Button('网络设置')
          .fontSize(14)
          .fontColor(COLOR_PRIMARY)
          .backgroundColor('#eff6ff')
          .borderRadius(8)
          .height(36)
          .onClick(() => {
            this.connectionDialogCtrl.open()
          })

        Column() {
          Text('最后更新')
            .fontSize(14)
            .fontColor('#8a94a6')
          Text(this.lastUpdateText)
            .fontSize(18)
            .fontWeight(FontWeight.Medium)
            .fontColor('#263042')
            .margin({ top: 3 })
        }
        .alignItems(HorizontalAlign.End)
      }
    }
    .width('100%')
    .padding({ left: 16, right: 16, top: 12, bottom: 12 })
    .backgroundColor(Color.White)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.05)', offsetX: 0, offsetY: 3 })
    .flexGrow(fillHeight ? 1 : 0)
    .justifyContent(fillHeight ? FlexAlign.SpaceBetween : FlexAlign.Start)
  }

  // ---------- 灯控卡（首页）----------
  @Builder
  ControlCard(fillHeight: boolean = false) {
    Column() {
      Row() {
        Text('灯')
          .fontSize(19)
          .fontWeight(FontWeight.Medium)
          .fontColor(COLOR_INK)
        Blank()
        Text(this.lightCmdMsg)
          .fontSize(15)
          .fontColor(this.lightCmdState === 'FAILED' || this.lightCmdState === 'UNKNOWN' ? COLOR_DANGER : '#8a94a6')
        Toggle({ type: ToggleType.Switch, isOn: this.lightOn })
          .selectedColor(COLOR_PRIMARY)
          .enabled(this.lightCmdState !== 'SENDING' && this.lightCmdState !== 'UNKNOWN' &&
            this.modeCmdState !== 'SENDING' && this.modeCmdState !== 'UNKNOWN' &&
            this.textCmdState !== 'SENDING' && this.textCmdState !== 'UNKNOWN')
          .onChange((isOn: boolean) => { this.toggleLight(isOn) })
      }
      .width('100%')

      Divider()
        .strokeWidth(1)
        .color(COLOR_LINE)
        .margin({ top: 12, bottom: 12 })

      Row() {
        Text('控制模式')
          .fontSize(19)
          .fontWeight(FontWeight.Medium)
          .fontColor(COLOR_INK)
        Blank()
        Text(this.modeCmdMsg)
          .fontSize(15)
          .fontColor(this.modeCmdState === 'FAILED' || this.modeCmdState === 'UNKNOWN' ? COLOR_DANGER : '#8a94a6')
          .margin({ right: 10 })
        this.ModeSegment()
      }
      .width('100%')
    }
    .width('100%')
    .padding(16)
    .backgroundColor(Color.White)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.05)', offsetX: 0, offsetY: 3 })
    .flexGrow(fillHeight ? 1 : 0)
    .justifyContent(fillHeight ? FlexAlign.SpaceBetween : FlexAlign.Start)
  }

  @Builder
  ModeSegment() {
    Row() {
      this.ModeButton('AUTO')
      this.ModeButton('REMOTE')
    }
    .padding(4)
    .backgroundColor('#eef2f7')
    .borderRadius(999)
  }

  @Builder
  ModeButton(m: string) {
    Text(m)
      .fontSize(16)
      .fontWeight(this.controlMode === m ? FontWeight.Bold : FontWeight.Normal)
      .fontColor(this.controlMode === m ? Color.White : '#5b6b84')
      .padding({ left: 20, right: 20, top: 8, bottom: 8 })
      .backgroundColor(this.controlMode === m ? COLOR_PRIMARY : Color.Transparent)
      .borderRadius(999)
      .enabled(this.lightCmdState !== 'SENDING' && this.lightCmdState !== 'UNKNOWN' &&
        this.modeCmdState !== 'SENDING' && this.modeCmdState !== 'UNKNOWN' &&
        this.textCmdState !== 'SENDING' && this.textCmdState !== 'UNKNOWN')
      .onClick(() => { this.requestModeSwitch(m) })
  }

  // ---------- 语音卡片（小星）：端侧 Native KWS → 唤醒后中继云端 ASR ----------
  @Builder
  VoiceCard() {
    Column({ space: 10 }) {
      Row() {
        Text('语音（小星）')
          .fontSize(18)
          .fontWeight(FontWeight.Medium)
          .fontColor(COLOR_INK)
        Blank()
        Text(this.voiceStateLabel())
          .fontSize(13)
          .fontColor(Color.White)
          .padding({ left: 10, right: 10, top: 4, bottom: 4 })
          .backgroundColor(this.voiceStateColor())
          .borderRadius(999)
      }
      .width('100%')

      Text(this.voiceDetail.length > 0 ? this.voiceDetail : '端侧离线唤醒监听中，直接说「小星小星」')
        .fontSize(14)
        .fontColor(COLOR_INK_SOFT)
        .width('100%')

      if (this.voiceTranscript.length > 0) {
        Text('识别文本：' + this.voiceTranscript)
          .fontSize(16)
          .fontColor(COLOR_INK)
          .width('100%')
      }

      if (this.voiceConfigError.length > 0) {
        Text('语音未配置：' + this.voiceConfigError)
          .fontSize(13)
          .fontColor(COLOR_DANGER)
          .width('100%')
      }

      Row({ space: 10 }) {
        Button(this.voiceState === VoiceState.LISTENING_WAKEWORD ? '正在等「小星」' : '开始聆听')
          .fontSize(16)
          .height(42)
          .padding({ left: 20, right: 20 })
          .backgroundColor(COLOR_PRIMARY)
          .fontColor(Color.White)
          .borderRadius(12)
          .enabled(this.voiceController !== null && this.voiceState === VoiceState.IDLE)
          .onClick(() => { this.startVoiceListening() })

        Button('停止')
          .fontSize(16)
          .height(42)
          .padding({ left: 20, right: 20 })
          .backgroundColor('#eceff4')
          .fontColor(COLOR_INK)
          .borderRadius(12)
          .enabled(this.voiceState !== VoiceState.IDLE)
          .onClick(() => { this.stopVoiceListening() })
      }
      .width('100%')

      Text('端侧离线 Native KWS 实时监听「小星小星」；未唤醒前 0 字节 PCM 出端；本地唤醒后流式上传麦克风并中继华为云 SIS ASR。平板不持有华为云 AK/SK。')
        .fontSize(13)
        .fontColor('#a5aebc')
        .width('100%')
    }
    .width('100%')
    .padding(14)
    .backgroundColor(Color.White)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.05)', offsetX: 0, offsetY: 3 })
  }

  // ---------- 底部输入栏（类聊天界面输入框 + 发送）----------
  @Builder
  TextInputCard() {
    Column({ space: 8 }) {
      Row({ space: 8 }) {
        TextInput({ text: $$this.draftText, placeholder: '输入消息，如：开灯 / 屋里有点暗 / 灯开了吗' })
          .layoutWeight(1)
          .height(46)
          .fontSize(18)
          .fontColor('#263042')
          .backgroundColor('#f4f6fa')
          .borderRadius(12)
          .onChange((value: string) => { this.draftText = value })
          .enabled(this.textCmdState !== 'SENDING' && this.textCmdState !== 'UNKNOWN' &&
            this.lightCmdState !== 'SENDING' && this.lightCmdState !== 'UNKNOWN' &&
            this.modeCmdState !== 'SENDING' && this.modeCmdState !== 'UNKNOWN')
        Button('发送')
          .fontSize(17)
          .height(44)
          .padding({ left: 26, right: 26 })
          .backgroundColor(COLOR_PRIMARY)
          .fontColor(Color.White)
          .borderRadius(12)
          .shadow({ radius: 8, color: 'rgba(47,107,255,0.25)', offsetX: 0, offsetY: 2 })
          .stateEffect(true)
          .enabled(this.draftText.trim().length > 0 && this.textCmdState !== 'SENDING')
          .onClick(() => { this.sendTextRequest() })
      }
      .width('100%')

      Text('自然语言提交 Product Agent：涉及实体动作会先请求授权；无法解析时如实返回 NEEDS_INPUT。')
        .fontSize(13)
        .fontColor('#aaaaaa')
        .width('100%')
    }
    .width('100%')
    .padding(14)
    .backgroundColor(Color.White)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.05)', offsetX: 0, offsetY: 3 })
  }

  @Builder
  LogCard() {
    Column() {
      Text('事件日志（最近 ' + MAX_LOG_ITEMS.toString() + ' 条）')
        .fontSize(19)
        .fontWeight(FontWeight.Medium)
        .fontColor(COLOR_INK)
        .margin({ bottom: 8 })

      Column({ space: 4 }) {
        this.LogRows()
      }
      .width('100%')
    }
    .width('100%')
    .padding(16)
    .backgroundColor(Color.White)
    .borderRadius(CARD_RADIUS)
    .shadow({ radius: 12, color: 'rgba(15,23,42,0.05)', offsetX: 0, offsetY: 3 })
  }
}
