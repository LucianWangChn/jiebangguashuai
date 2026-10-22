import { ServiceClient, ServiceRecord, ServiceStep, ServiceUncertainError } from './ServiceClient'

// This panel is a Product Agent consumer. Source/static verification is not
// evidence of HAP build, signed installation, or real tablet interoperability.
@Component
export struct ServicePanel {
  @Prop @Watch('deploymentChanged') demoMode: boolean = false
  @StorageProp('jbg.productAgent.baseUrl') @Watch('deploymentChanged') baseUrl: string = ''
  @StorageProp('jbg.productAgent.principal') @Watch('deploymentChanged') principal: string = ''
  @StorageProp('jbg.productAgent.serviceToken') @Watch('deploymentChanged') serviceToken: string = ''
  @StorageProp('jbg.productAgent.lightingDeviceId') @Watch('deploymentChanged') deviceId: string = ''
  @State serviceId: string = ''
  @State controlText: string = ''
  @State record: ServiceRecord | null = null
  @State busy: boolean = false
  @State ready: boolean = false
  @State detail: string = ''
  @State pendingId: string = ''
  private client: ServiceClient = ServiceClient.get()
  private epoch: number = 0

  aboutToAppear(): void {
    this.deploymentChanged()
  }

  aboutToDisappear(): void {
    this.epoch += 1
  }

  private deploymentChanged(): void {
    this.epoch += 1
    this.busy = false
    this.record = null
    this.ready = !this.demoMode && this.client.configurationReady()
    this.pendingId = this.client.pendingServiceId()
    this.detail = this.ready ? '' : '服务面板需部署独立服务凭据；原有灯控和对话入口可继续使用'
    if (this.pendingId.length > 0) {
      this.serviceId = this.pendingId
      this.detail = '上次提交结果待确认，请查询同一服务'
    }
  }

  private async query(): Promise<void> {
    if (!this.ready || this.busy) { return }
    const epoch: number = this.epoch
    const serviceId: string = this.pendingId.length > 0 ? this.pendingId : this.serviceId.trim()
    this.busy = true
    this.record = null
    try {
      const record: ServiceRecord = await this.client.get(serviceId)
      if (epoch !== this.epoch) { return }
      this.record = record
      this.serviceId = record.service_id
      this.detail = this.client.pendingServiceId().length > 0 ? '提交结果仍待确认，请继续查询原服务' : ''
    } catch (error) {
      if (epoch === this.epoch) { this.detail = (error as Error).message }
    } finally {
      if (epoch === this.epoch) {
        this.pendingId = this.client.pendingServiceId()
        this.busy = false
      }
    }
  }

  private async create(): Promise<void> {
    if (!this.ready || this.busy || this.pendingId.length > 0) { return }
    const epoch: number = this.epoch
    this.busy = true
    this.record = null
    try {
      const record: ServiceRecord = await this.client.create(this.serviceId.trim(), this.controlText)
      if (epoch !== this.epoch) { return }
      this.record = record
      this.detail = '计划已创建，请核对步骤后确认；其他已授权端可按同一 ID 查询'
    } catch (error) {
      if (epoch === this.epoch) {
        this.detail = (error as Error).message
        if (error instanceof ServiceUncertainError) { this.record = null }
      }
    } finally {
      if (epoch === this.epoch) {
        this.pendingId = this.client.pendingServiceId()
        this.busy = false
      }
    }
  }

  private async decide(action: string): Promise<void> {
    if (!this.ready || this.busy || this.record === null || this.pendingId.length > 0) { return }
    const epoch: number = this.epoch
    const reviewed: ServiceRecord = this.record
    this.busy = true
    try {
      const updated: ServiceRecord = await this.client.decide(reviewed, action)
      if (epoch !== this.epoch) { return }
      this.record = updated
      this.detail = ''
    } catch (error) {
      if (epoch === this.epoch) { this.detail = (error as Error).message }
    } finally {
      if (epoch === this.epoch) {
        this.pendingId = this.client.pendingServiceId()
        this.busy = false
      }
    }
  }

  private canDecide(status: string): boolean {
    return this.ready && !this.busy && this.pendingId.length === 0 && this.record !== null && this.record.status === status
  }

  private stateLabel(): string {
    if (this.record === null) { return '尚未查询服务' }
    switch (this.record.status) {
      case 'PENDING_CONFIRMATION': return '待确认'
      case 'CONFIRMED': return '已确认，等待执行窗口'
      case 'RUNNING': return '执行中'
      case 'SUCCESS': return '已完成'
      case 'DENIED': return '已拒绝'
      case 'PARTIAL': return '部分完成，请核对步骤'
      case 'UNKNOWN': return '结果待核实，停止自动执行'
      case 'EXPIRED': return '执行窗口已过'
      case 'FAILED': return '执行失败'
      default: return this.record.status
    }
  }

  build() {
    Scroll() {
      Column({ space: 14 }) {
        Text('服务任务').fontSize(24).fontWeight(FontWeight.Bold).fontColor('#0f172a').width('100%')
        Text('创建计划后需明确确认。各端通过同一 Agent 查询服务，设备结果以步骤回读为准。')
          .fontSize(14).fontColor('#64748b').width('100%')
        TextInput({ text: $$this.serviceId, placeholder: '服务 ID：查询已有计划，或填写新 ID' })
          .enabled(this.ready && !this.busy && this.pendingId.length === 0)
        Text('创建目标设备：' + (this.deviceId.length > 0 ? this.deviceId : '未配置'))
          .fontSize(14).fontColor('#64748b').width('100%')
        TextInput({ text: $$this.controlText, placeholder: '明确控制：开灯 / 关灯 / 将灯光控制模式切换为 AUTO' })
          .enabled(this.ready && !this.busy && this.pendingId.length === 0)
        Row({ space: 12 }) {
          Button('创建单步计划').backgroundColor('#2f6bff')
            .enabled(this.ready && !this.busy && this.pendingId.length === 0 && this.serviceId.trim().length > 0 && this.controlText.trim().length > 0)
            .onClick(() => { this.create() })
          Button(this.busy ? '处理中…' : '查询同一服务').backgroundColor('#0d9488')
            .enabled(this.ready && !this.busy && this.serviceId.trim().length > 0)
            .onClick(() => { this.query() })
        }.width('100%')
        if (this.detail.length > 0) {
          Text(this.detail).fontSize(14).fontColor('#b45309').width('100%')
        }
        if (this.pendingId.length > 0) {
          Text('待核实服务：' + this.pendingId +
            (this.client.pendingActionId().length > 0 ? '；原操作：' + this.client.pendingActionId() : ''))
            .fontSize(13).fontColor('#64748b').width('100%')
        }
        Text(this.stateLabel()).fontSize(20).fontWeight(FontWeight.Medium).fontColor('#0f172a').width('100%')
        if (this.record !== null) {
          Text('服务 ' + this.record.service_id + ' · 计划版本 ' + this.record.plan_revision.toString() + ' · 状态版本 ' + this.record.version.toString())
            .fontSize(14).fontColor('#64748b').width('100%')
          ForEach(this.record.steps, (step: ServiceStep) => {
            Column({ space: 4 }) {
              Text(step.device_id + '：' + step.text).fontSize(17).fontColor('#0f172a').width('100%')
              Text('步骤状态：' + step.status).fontSize(14).fontColor('#64748b').width('100%')
            }.width('100%').padding(12).backgroundColor('#f1f5f9').borderRadius(10)
          }, (step: ServiceStep) => step.step_id)
          Text('确认有效至 ' + new Date(this.record.confirmation_expires_at * 1000).toLocaleString())
            .fontSize(13).fontColor('#64748b').width('100%')
          Text('执行窗口：' + new Date(this.record.execute_after * 1000).toLocaleString() + ' — ' +
            new Date(this.record.execute_before * 1000).toLocaleString())
            .fontSize(13).fontColor('#64748b').width('100%')
          Row({ space: 12 }) {
            Button('确认计划').backgroundColor('#2f6bff').enabled(this.canDecide('PENDING_CONFIRMATION'))
              .onClick(() => { this.decide('APPROVE') })
            Button('拒绝').backgroundColor('#64748b').enabled(this.canDecide('PENDING_CONFIRMATION'))
              .onClick(() => { this.decide('DENY') })
            Button('在窗口内执行').backgroundColor('#0d9488').enabled(this.canDecide('CONFIRMED'))
              .onClick(() => { this.decide('EXECUTE') })
          }.width('100%')
        }
      }.width('100%').padding(16).backgroundColor(Color.White).borderRadius(16)
    }.width('100%').height('100%').scrollBar(BarState.Auto)
  }
}
