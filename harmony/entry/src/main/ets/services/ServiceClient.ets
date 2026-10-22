// Persistent service plans belong to the Cangjie Agent. This client never
// contacts Gateway or constructs a device command. Pending POST identity is
// retained in process memory across service-panel navigation, without retries.
import http from '@ohos.net.http'

export interface ServiceStep {
  step_id: string
  device_id: string
  text: string
  status: string
}

export interface ServiceRecord {
  service_id: string
  principal: string
  version: number
  plan_revision: number
  status: string
  nonce: string
  confirmation_expires_at: number
  execute_after: number
  execute_before: number
  steps: ServiceStep[]
  last_action_id: string | null
}

interface ServiceDeployment {
  baseUrl: string
  token: string
  principal: string
  lightingDeviceId: string
  generation: number
}

interface CreateStep {
  step_id: string
  device_id: string
  text: string
}

interface CreateService {
  service_id: string
  principal: string
  steps: CreateStep[]
}

interface ServiceAction {
  service_id: string
  principal: string
  action_id: string
  plan_revision: number
  nonce: string
  action: string
}

class ServiceHttpError extends Error {
  readonly status: number

  constructor(status: number) {
    super('服务请求被拒绝（HTTP ' + status.toString() + '），请查询当前服务')
    this.status = status
  }
}

export class ServiceUncertainError extends Error {
  constructor() {
    super('提交结果待确认，已保留原操作标识；请只查询同一服务')
  }
}

export class ServiceClient {
  private static readonly shared: ServiceClient = new ServiceClient()
  private scope: ServiceDeployment | null = null
  private generation: number = 0
  private pendingCreate: CreateService | null = null
  private pendingAction: ServiceAction | null = null

  static get(): ServiceClient {
    return ServiceClient.shared
  }

  configurationReady(): boolean {
    try {
      this.deployment()
      return true
    } catch (_) {
      return false
    }
  }

  pendingServiceId(): string {
    if (this.pendingCreate !== null) {
      return this.pendingCreate.service_id
    }
    return this.pendingAction === null ? '' : this.pendingAction.service_id
  }

  pendingActionId(): string {
    return this.pendingAction === null ? '' : this.pendingAction.action_id
  }

  async create(serviceId: string, text: string): Promise<ServiceRecord> {
    const deployment: ServiceDeployment = this.deployment()
    this.requireIdentifier(serviceId, 40)
    if (this.pendingServiceId().length > 0) {
      throw new Error('上次提交结果尚未确认，请先查询同一服务')
    }
    if (text.trim().length === 0) {
      throw new Error('请输入明确控制文本')
    }
    const request: CreateService = {
      service_id: serviceId,
      principal: deployment.principal,
      steps: [{ step_id: 'control', device_id: deployment.lightingDeviceId, text: text.trim() }]
    }
    this.pendingCreate = request
    try {
      const response: string = await this.request(deployment, '/api/v1/services', http.RequestMethod.POST, JSON.stringify(request))
      const record: ServiceRecord = this.parse(response, serviceId, deployment)
      this.validateCreatedPlan(record, request)
      if (this.pendingCreate === request) { this.pendingCreate = null }
      return record
    } catch (error) {
      if (error instanceof ServiceHttpError && error.status >= 400 && error.status < 500) {
        if (this.pendingCreate === request) { this.pendingCreate = null }
        throw error
      }
      throw new ServiceUncertainError()
    }
  }

  async get(serviceId: string): Promise<ServiceRecord> {
    const deployment: ServiceDeployment = this.deployment()
    this.requireIdentifier(serviceId, 40)
    const pendingId: string = this.pendingServiceId()
    if (pendingId.length > 0 && pendingId !== serviceId) {
      throw new Error('上次提交结果尚未确认，只能查询原服务')
    }
    const path: string = '/api/v1/services?service_id=' + encodeURIComponent(serviceId) +
      '&principal=' + encodeURIComponent(deployment.principal)
    const createToResolve: CreateService | null = this.pendingCreate
    const actionToResolve: ServiceAction | null = this.pendingAction
    const response: string = await this.request(deployment, path, http.RequestMethod.GET)
    const record: ServiceRecord = this.parse(response, serviceId, deployment)
    if (createToResolve !== null && this.pendingCreate === createToResolve && createToResolve.service_id === serviceId) {
      this.validateCreatedPlan(record, createToResolve)
      this.pendingCreate = null
    }
    if (actionToResolve !== null && this.pendingAction === actionToResolve && actionToResolve.service_id === serviceId) {
      if (record.last_action_id === actionToResolve.action_id ||
        (record.status !== 'PENDING_CONFIRMATION' && record.status !== 'CONFIRMED') ||
        (record.status === 'CONFIRMED' && actionToResolve.action !== 'EXECUTE')) {
        this.pendingAction = null
      }
    }
    return record
  }

  async decide(record: ServiceRecord, action: string): Promise<ServiceRecord> {
    const deployment: ServiceDeployment = this.deployment()
    this.requireIdentifier(record.service_id, 40)
    if (record.principal !== deployment.principal || this.pendingServiceId().length > 0) {
      throw new Error('当前身份或未确认操作不允许提交新决定')
    }
    if (action !== 'APPROVE' && action !== 'DENY' && action !== 'EXECUTE') {
      throw new Error('不支持的服务决定')
    }
    const request: ServiceAction = {
      service_id: record.service_id,
      principal: deployment.principal,
      action_id: 'tablet-' + Date.now().toString(36) + '-' + Math.floor(Math.random() * 1000000000).toString(36),
      plan_revision: record.plan_revision,
      nonce: record.nonce,
      action: action
    }
    // Save before POST. An uncertain result never allocates a replacement ID.
    this.pendingAction = request
    try {
      const response: string = await this.request(deployment, '/api/v1/service-actions', http.RequestMethod.POST, JSON.stringify(request))
      const updated: ServiceRecord = this.parse(response, record.service_id, deployment)
      if (updated.last_action_id !== request.action_id) {
        throw new Error('服务响应缺少本次决定的收据，请查询原服务')
      }
      if (this.pendingAction === request) { this.pendingAction = null }
      return updated
    } catch (error) {
      if (error instanceof ServiceHttpError && error.status >= 400 && error.status < 500) {
        if (this.pendingAction === request) { this.pendingAction = null }
        throw error
      }
      throw new ServiceUncertainError()
    }
  }

  private deployment(): ServiceDeployment {
    try {
      return this.readDeployment()
    } catch (error) {
      // An invalid/cleared configuration is also a deployment boundary. A later
      // return to the same values must not revive an earlier in-flight request.
      if (this.scope !== null) { this.generation += 1 }
      this.scope = null
      this.pendingCreate = null
      this.pendingAction = null
      throw error
    }
  }

  private readDeployment(): ServiceDeployment {
    const baseRaw: string = this.required('jbg.productAgent.baseUrl')
    const base: string = baseRaw.endsWith('/') ? baseRaw.slice(0, -1) : baseRaw
    if (!/^https?:\/\/[^\/?#@\s]+$/.test(base)) {
      throw new Error('服务地址未正确配置')
    }
    const current: ServiceDeployment = {
      baseUrl: base,
      token: this.required('jbg.productAgent.serviceToken'),
      principal: this.required('jbg.productAgent.principal'),
      lightingDeviceId: this.required('jbg.productAgent.lightingDeviceId'),
      generation: this.generation
    }
    if (current.token.length < 24) {
      throw new Error('服务凭据未正确配置')
    }
    if (this.scope === null || !this.sameDeployment(this.scope, current)) {
      this.generation += 1
      this.pendingCreate = null
      this.pendingAction = null
    }
    current.generation = this.generation
    this.scope = current
    return current
  }

  private required(key: string): string {
    const value: string | undefined = AppStorage.get<string>(key)
    if (value === undefined || value.trim().length === 0) {
      throw new Error('服务面板未配置独立凭据或身份')
    }
    return value.trim()
  }

  private sameDeployment(a: ServiceDeployment, b: ServiceDeployment): boolean {
    return a.baseUrl === b.baseUrl && a.token === b.token && a.principal === b.principal &&
      a.lightingDeviceId === b.lightingDeviceId
  }

  private stillCurrent(expected: ServiceDeployment): boolean {
    try {
      const current: ServiceDeployment = this.deployment()
      return expected.generation === current.generation && this.sameDeployment(expected, current)
    } catch (_) {
      return false
    }
  }

  private requireIdentifier(value: string, limit: number): void {
    if (value.length > limit || !/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(value)) {
      throw new Error('服务 ID 需以字母或数字开头，限字母、数字、下划线和短横线，最多 40 字符')
    }
  }

  private parse(text: string, serviceId: string, deployment: ServiceDeployment): ServiceRecord {
    const record: ServiceRecord = JSON.parse(text) as ServiceRecord
    if (!this.stillCurrent(deployment) || record === null || record.service_id !== serviceId || record.principal !== deployment.principal ||
      !Number.isSafeInteger(record.version) || record.version < 1 || record.plan_revision !== 1 ||
      typeof record.nonce !== 'string' || record.nonce.length === 0 || record.nonce.length > 256 ||
      !this.validStatus(record.status) || !Number.isSafeInteger(record.confirmation_expires_at) ||
      !Number.isSafeInteger(record.execute_after) || !Number.isSafeInteger(record.execute_before) ||
      record.confirmation_expires_at <= 0 || record.execute_after < 0 || record.execute_before <= record.execute_after ||
      !(record.last_action_id === null || typeof record.last_action_id === 'string') ||
      !Array.isArray(record.steps) || record.steps.length < 1 || record.steps.length > 8) {
      throw new Error('服务响应身份、计划版本或格式不匹配')
    }
    for (const step of record.steps) {
      if (step === null || typeof step.step_id !== 'string' || typeof step.device_id !== 'string' ||
        typeof step.text !== 'string' || typeof step.status !== 'string') {
        throw new Error('服务步骤格式不匹配')
      }
    }
    return record
  }

  private validStatus(status: string): boolean {
    return status === 'PENDING_CONFIRMATION' || status === 'CONFIRMED' || status === 'RUNNING' ||
      status === 'SUCCESS' || status === 'DENIED' || status === 'PARTIAL' || status === 'UNKNOWN' ||
      status === 'EXPIRED' || status === 'FAILED'
  }

  private validateCreatedPlan(record: ServiceRecord, request: CreateService): void {
    const expected: CreateStep = request.steps[0]
    if (record.steps.length !== 1 || record.steps[0].step_id !== expected.step_id ||
      record.steps[0].device_id !== expected.device_id || record.steps[0].text !== expected.text) {
      throw new Error('此服务 ID 已有不同计划，不能确认上次创建结果')
    }
  }

  private request(deployment: ServiceDeployment, path: string, method: http.RequestMethod, body?: string): Promise<string> {
    if (!this.stillCurrent(deployment)) {
      return Promise.reject(new Error('服务部署已改变，请重新查询'))
    }
    const request = http.createHttp()
    const options: http.HttpRequestOptions = {
      method: method,
      header: { 'Accept': 'application/json', 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + deployment.token },
      connectTimeout: 5000,
      readTimeout: 10000
    }
    if (body !== undefined) {
      options.extraData = body
    }
    return request.request(deployment.baseUrl + path, options)
      .then((response: http.HttpResponse) => {
        if (!this.stillCurrent(deployment)) {
          throw new Error('服务部署已改变，忽略旧响应')
        }
        if (response.responseCode === 200 || response.responseCode === 201 || response.responseCode === 202) {
          return response.result as string
        }
        throw new ServiceHttpError(response.responseCode)
      })
      .finally(() => { request.destroy() })
  }
}
