import { AbilityConstant, UIAbility, Want } from '@kit.AbilityKit'
import { hilog } from '@kit.PerformanceAnalysisKit'
import { window } from '@kit.ArkUI'
import preferences from '@ohos.data.preferences'
import asset from '@ohos.security.asset'
import util from '@ohos.util'

export default class EntryAbility extends UIAbility {
  onCreate(want: Want, _launchParam: AbilityConstant.LaunchParam): void {
    // Product Agent configuration is restored before the page activates. A
    // launch Want may update it, but is not required after first deployment.
    AppStorage.setOrCreate<boolean>('jbg.productAgent.deploymentReady', false)
    void this.restoreDeployment(want)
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

  private async restoreDeployment(want: Want): Promise<void> {
    try {
      const store = await preferences.getPreferences(this.context, 'jbg_product_agent_deployment')
      const parameters: Record<string, Object> | undefined = want.parameters
      const nonSecretKeys: Array<string> = [
        'jbg.productAgent.baseUrl',
        'jbg.productAgent.principal',
        'jbg.productAgent.lightingDeviceId',
        'jbg.productAgent.environmentDeviceId'
      ]
      for (const key of nonSecretKeys) {
        const fromWant = this.readWantString(parameters, key)
        const value = fromWant.length > 0 ? fromWant : String(store.getSync(key, ''))
        if (value.length > 0) {
          AppStorage.setOrCreate<string>(key, value)
          if (fromWant.length > 0) {
            await store.put(key, value)
          }
        }
      }
      await store.flush()

      const tokenFromWant = this.readWantString(parameters, 'jbg.productAgent.apiToken')
      const token = tokenFromWant.length > 0 ? tokenFromWant : await this.readAgentToken()
      if (token.length > 0) {
        AppStorage.setOrCreate<string>('jbg.productAgent.apiToken', token)
      }
      if (tokenFromWant.length > 0) {
        await this.writeAgentToken(tokenFromWant)
      }
      hilog.info(0x4A42, 'JBGAgent', '%{public}s', 'Product Agent deployment restored')
    } catch (_error) {
      // The page remains fail-closed until a valid deployment is available.
      hilog.error(0x4A42, 'JBGAgent', '%{public}s', 'Product Agent deployment restore failed')
    } finally {
      AppStorage.setOrCreate<boolean>('jbg.productAgent.deploymentReady', true)
    }
  }

  private readWantString(parameters: Record<string, Object> | undefined, key: string): string {
    if (parameters === undefined) {
      return ''
    }
    const raw: Object | undefined = parameters[key]
    if (typeof raw !== 'string') {
      return ''
    }
    return raw.trim()
  }

  private async writeAgentToken(token: string): Promise<void> {
    const encoder = new util.TextEncoder()
    const attributes = new Map<asset.Tag, asset.Value>()
    attributes.set(asset.Tag.ALIAS, encoder.encode('jbg.productAgent.apiToken'))
    attributes.set(asset.Tag.SECRET, encoder.encode(token))
    attributes.set(asset.Tag.ACCESSIBILITY, asset.Accessibility.DEVICE_FIRST_UNLOCKED)
    attributes.set(asset.Tag.IS_PERSISTENT, true)
    attributes.set(asset.Tag.CONFLICT_RESOLUTION, asset.ConflictResolution.OVERWRITE)
    await asset.add(attributes)
  }

  private async readAgentToken(): Promise<string> {
    const encoder = new util.TextEncoder()
    const query = new Map<asset.Tag, asset.Value>()
    query.set(asset.Tag.ALIAS, encoder.encode('jbg.productAgent.apiToken'))
    query.set(asset.Tag.RETURN_TYPE, asset.ReturnType.ALL)
    const results = await asset.query(query)
    if (results.length !== 1) {
      return ''
    }
    const secret = results[0].get(asset.Tag.SECRET)
    if (!(secret instanceof Uint8Array)) {
      return ''
    }
    return new util.TextDecoder().decode(secret)
  }
}
