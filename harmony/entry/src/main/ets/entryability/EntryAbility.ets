import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit'
import { hilog } from '@kit.PerformanceAnalysisKit'
import { window } from '@kit.ArkUI'
import dataPreferences from '@ohos.data.preferences'

const DOMAIN = 0x4A42
const TAG = 'EntryAbility'
const PREF_NAME = 'jbg_finals_config'

const MANAGED_KEYS: string[] = [
  'jbg.productAgent.baseUrl',
  'jbg.productAgent.apiToken',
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

const DEFAULT_CONFIG: Record<string, string> = {
  'jbg.productAgent.baseUrl': 'http://192.168.43.39:8795',
  'jbg.productAgent.apiToken': 'finals-agent-518c0686232849e786ba241a00195ade',
  'jbg.productAgent.principal': 'harmony-user',
  'jbg.productAgent.lightingDeviceId': 'room_node_01',
  'jbg.productAgent.environmentDeviceId': 'env_node_01',
  'jbg.voice.relayUrl': 'ws://192.168.43.39:8796',
  'jbg.voice.relayToken': 'finals-relay-a6f9913f8f9c471baaa2220ac163d2fa',
  'jbg.voice.commandTimeoutSeconds': '12',
  'jbg.voice.manualWakeEnabled': 'true',
  'jbg.voice.tunneledRelay': 'false',
  'jbg.finals.keepScreenOn': 'true'
}

export default class EntryAbility extends UIAbility {
  private mainWindow: window.Window | null = null

  onCreate(want: Want, _launchParam: AbilityConstant.LaunchParam): void {
    // 优先从 Want 注入并持久化；无 Want 时自动从私有持久存储读取。
    this.syncDeployment(want)
    hilog.info(DOMAIN, TAG, 'EntryAbility created and deployment synchronized')
  }

  onWindowStageCreate(windowStage: window.WindowStage): void {
    try {
      this.mainWindow = windowStage.getMainWindowSync()
      // 决赛模式下主窗口屏幕保持常亮
      this.mainWindow.setWindowKeepScreenOn(true).then(() => {
        hilog.info(DOMAIN, TAG, 'MainWindow keep screen on: true')
      }).catch((err: Error) => {
        hilog.error(DOMAIN, TAG, 'setWindowKeepScreenOn failed: %{public}s', err.message)
      })
    } catch (e) {
      hilog.error(DOMAIN, TAG, 'Failed to get main window: %{public}s', (e as Error).message)
    }

    windowStage.loadContent('pages/index', (error) => {
      if (error.code) {
        hilog.error(DOMAIN, TAG, 'Failed to load page: %{public}s', JSON.stringify(error) ?? '')
        return
      }
      hilog.info(DOMAIN, TAG, 'Product Agent page loaded')
    })
  }

  onWindowStageDestroy(): void {
    this.mainWindow = null
    hilog.info(DOMAIN, TAG, 'Product Agent window destroyed')
  }

  onForeground(): void {
    if (this.mainWindow !== null) {
      this.mainWindow.setWindowKeepScreenOn(true).catch(() => {})
    }
    // 通知页面前台唤醒，触发 KWS 与连接自恢复
    AppStorage.setOrCreate<number>('jbg.app.foregroundEpoch', Date.now())
    hilog.info(DOMAIN, TAG, 'Product Agent foreground')
  }

  onBackground(): void {
    if (this.mainWindow !== null) {
      this.mainWindow.setWindowKeepScreenOn(false).catch(() => {})
    }
    hilog.info(DOMAIN, TAG, 'Product Agent background')
  }

  onDestroy(): void {
    hilog.info(DOMAIN, TAG, 'EntryAbility destroyed')
  }

  /**
   * 部署配置同步：
   * 1. 若 Want 带有受控参数，保存至私有 Preferences 并写入 AppStorage；
   * 2. 若 Want 缺参（例如桌面点击冷启），从 Preferences 读取已有值；
   * 3. 若 Preferences 也无值，自动注入 DEFAULT_CONFIG，确保开箱即用、开机即连。
   */
  private syncDeployment(want: Want): void {
    let pref: dataPreferences.Preferences | null = null
    try {
      pref = dataPreferences.getPreferencesSync(this.context, { name: PREF_NAME })
    } catch (e) {
      hilog.warn(DOMAIN, TAG, 'getPreferencesSync failed: %{public}s', (e as Error).message)
    }

    const parameters: Record<string, Object> | undefined = want.parameters
    let hasNewValues = false

    for (const key of MANAGED_KEYS) {
      let val: string = ''
      // 1. 检查传入参数
      if (parameters !== undefined && parameters[key] !== undefined) {
        const raw: Object = parameters[key]
        if (typeof raw === 'string') {
          val = raw.trim()
        }
      }

      if (val.length > 0) {
        // 传入有效新值，保存到 Preferences
        AppStorage.setOrCreate<string>(key, val)
        if (pref !== null) {
          pref.putSync(key, val)
          hasNewValues = true
        }
      } else {
        // 未传新值，从 Preferences 读取
        let storedVal: string = ''
        if (pref !== null && pref.hasSync(key)) {
          const stored: dataPreferences.ValueType = pref.getSync(key, '')
          if (typeof stored === 'string') {
            storedVal = stored.trim()
          }
        }
        // 如果 Preferences 也没有，使用开箱即用默认值
        if (storedVal.length === 0 && DEFAULT_CONFIG[key] !== undefined) {
          storedVal = DEFAULT_CONFIG[key]
          if (pref !== null) {
            pref.putSync(key, storedVal)
            hasNewValues = true
          }
        }
        if (storedVal.length > 0) {
          AppStorage.setOrCreate<string>(key, storedVal)
        }
      }
    }

    if (pref !== null && hasNewValues) {
      try {
        pref.flushSync()
        hilog.info(DOMAIN, TAG, 'Deployment preferences flushed to private storage')
      } catch (e) {
        hilog.warn(DOMAIN, TAG, 'Preferences flushSync failed: %{public}s', (e as Error).message)
      }
    }
  }
}
