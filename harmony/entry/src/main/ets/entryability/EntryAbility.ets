import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit'
import { hilog } from '@kit.PerformanceAnalysisKit'
import { window } from '@kit.ArkUI'

const DOMAIN = 0x4A42
const TAG = 'EntryAbility'

const MANAGED_KEYS: string[] = [
  'jbg.productAgent.baseUrl',
  'jbg.productAgent.apiToken',
  'jbg.productAgent.serviceToken',
  'jbg.productAgent.principal',
  'jbg.productAgent.lightingDeviceId',
  'jbg.productAgent.environmentDeviceId',
  'jbg.voice.relayUrl',
  'jbg.voice.relayToken',
  'jbg.voice.commandTimeoutSeconds',
  'jbg.voice.manualWakeEnabled',
  'jbg.voice.tunneledRelay',
  'jbg.finals.keepScreenOn'
]

export default class EntryAbility extends UIAbility {
  private mainWindow: window.Window | null = null
  private windowStage: window.WindowStage | null = null

  onCreate(want: Want, _launchParam: AbilityConstant.LaunchParam): void {
    this.syncDeployment(want)
    hilog.info(DOMAIN, TAG, 'EntryAbility created')
  }

  onNewWant(want: Want, _launchParam: AbilityConstant.LaunchParam): void {
    // A warm launch replaces every managed key, including absent values.
    this.syncDeployment(want)
    this.updateKeepScreenOn()
    if (this.windowStage !== null) {
      this.loadProductPage(this.windowStage)
    }
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    this.windowStage = windowStage
    try {
      this.mainWindow = windowStage.getMainWindowSync()
      this.updateKeepScreenOn()
    } catch (_) {
      hilog.error(DOMAIN, TAG, 'Failed to get main window')
    }
    this.loadProductPage(windowStage)
  }

  onWindowStageDestroy(): void {
    this.mainWindow = null
    this.windowStage = null
    hilog.info(DOMAIN, TAG, 'Product Agent window destroyed')
  }

  onForeground(): void {
    this.updateKeepScreenOn()
    AppStorage.setOrCreate<number>('jbg.app.foregroundEpoch', Date.now())
  }

  onBackground(): void {
    if (this.mainWindow !== null) {
      this.mainWindow.setWindowKeepScreenOn(false).catch(() => {})
    }
  }

  onDestroy(): void {
    // Deployment credentials are deliberately not persisted in private preferences.
    for (const key of MANAGED_KEYS) {
      AppStorage.setOrCreate<string>(key, '')
    }
  }

  private updateKeepScreenOn(): void {
    if (this.mainWindow !== null) {
      const enabled: boolean = AppStorage.get<string>('jbg.finals.keepScreenOn') === 'true'
      this.mainWindow.setWindowKeepScreenOn(enabled).catch(() => {
        hilog.warn(DOMAIN, TAG, 'setWindowKeepScreenOn failed')
      })
    }
  }

  private loadProductPage(windowStage: window.WindowStage): void {
    windowStage.loadContent('pages/index', (error) => {
      if (error.code) {
        hilog.error(DOMAIN, TAG, 'Failed to load Product Agent page')
      }
    })
  }

  private syncDeployment(want: Want): void {
    const parameters: Record<string, Object> | undefined = want.parameters
    for (const key of MANAGED_KEYS) {
      let value: string = ''
      if (parameters !== undefined && parameters[key] !== undefined) {
        const raw: Object = parameters[key]
        if (typeof raw === 'string') {
          value = raw.trim()
        }
      }
      // No defaults and no recovery of values from the previous machine.
      AppStorage.setOrCreate<string>(key, value)
    }
  }
}
