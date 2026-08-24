import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit'
import { hilog } from '@kit.PerformanceAnalysisKit'
import { window } from '@kit.ArkUI'

export default class EntryAbility extends UIAbility {
  onCreate(want: Want, _launchParam: AbilityConstant.LaunchParam): void {
    // Product Agent 地址和 Agent Token 只能由受控启动参数注入。
    // EntryAbility 不提供凭据默认值，也不感知 Gateway 或 IoTDA。
    this.injectDeployment(want)
    hilog.info(0x4A42, 'JBGAgent', '%{public}s', 'EntryAbility created')
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    windowStage.loadContent('pages/index', (error) => {
      if (error.code) {
        hilog.error(0x4A42, 'JBGAgent', 'Failed to load page: %{public}s', JSON.stringify(error) ?? '')
        return
      }
      hilog.info(0x4A42, 'JBGAgent', '%{public}s', 'Product Agent page loaded')
    })
  }

  onWindowStageDestroy(): void {
    hilog.info(0x4A42, 'JBGAgent', '%{public}s', 'Product Agent window destroyed')
  }

  onForeground(): void {
    hilog.info(0x4A42, 'JBGAgent', '%{public}s', 'Product Agent foreground')
  }

  onBackground(): void {
    hilog.info(0x4A42, 'JBGAgent', '%{public}s', 'Product Agent background')
  }

  onDestroy(): void {
    hilog.info(0x4A42, 'JBGAgent', '%{public}s', 'EntryAbility destroyed')
  }

  private injectDeployment(want: Want): void {
    const parameters: Record<string, Object> | undefined = want.parameters
    if (parameters === undefined) {
      return
    }
    this.injectString(parameters, 'jbg.productAgent.baseUrl')
    this.injectString(parameters, 'jbg.productAgent.apiToken')
    this.injectString(parameters, 'jbg.productAgent.principal')
    this.injectString(parameters, 'jbg.productAgent.lightingDeviceId')
    this.injectString(parameters, 'jbg.productAgent.environmentDeviceId')
  }

  private injectString(parameters: Record<string, Object>, key: string): void {
    const raw: Object | undefined = parameters[key]
    if (typeof raw !== 'string') {
      return
    }
    const value: string = raw.trim()
    if (value.length > 0) {
      AppStorage.setOrCreate<string>(key, value)
    }
  }
}
