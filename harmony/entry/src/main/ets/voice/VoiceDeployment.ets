// VoiceDeployment.ets —— 平板语音链路的部署配置（relay 地址 / 局域网令牌 / 超时）。
//
// 与 Product Agent 部署一致：地址和令牌只能由受控部署层在页面加载前通过
// AppStorage 注入。源码不含默认主机、默认令牌、华为云 AK/SK，也不感知 Gateway、
// IoTDA 或 MQTT；平板只在本地唤醒之后上传 16 kHz / 16-bit / 单声道 PCM。
//
// 平板不能把 relay 指向自身环回地址：relay 运行在现场电脑上，环回地址在平板上
// 必然不可达，属于部署错误而不是可降级情况，因此这里直接 fail closed。
//
// 唯一例外是 hdc 反向隧道：`hdc rport tcp:8796 tcp:8796` 会把平板上 127.0.0.1:8796
// 的入站连接转发到现场电脑的 8796，此时平板侧地址必然是环回地址。这种部署必须由
// 部署层显式打开 jbg.voice.tunneledRelay=true，默认保持关闭，避免把真实部署错误
// 静默成“能连上但一直失败”。

export class VoiceDeploymentKeys {
  static readonly RELAY_URL_KEY: string = 'jbg.voice.relayUrl'
  static readonly RELAY_TOKEN_KEY: string = 'jbg.voice.relayToken'
  static readonly TIMEOUT_SECONDS_KEY: string = 'jbg.voice.commandTimeoutSeconds'
  static readonly MANUAL_WAKE_KEY: string = 'jbg.voice.manualWakeEnabled'
  static readonly TUNNELED_RELAY_KEY: string = 'jbg.voice.tunneledRelay'
}

export interface VoiceDeploymentConfig {
  relayUrl: string
  relayToken: string
  commandTimeoutSeconds: number
  manualWakeEnabled: boolean
}

export class VoiceDeployment {
  // relay 在局域网监听时要求 >=24 字符令牌（与 voice/relay.py 的校验一致）。
  static readonly MIN_RELAY_TOKEN_LENGTH: number = 24
  static readonly DEFAULT_TIMEOUT_SECONDS: number = 15
  static readonly MIN_TIMEOUT_SECONDS: number = 5
  static readonly MAX_TIMEOUT_SECONDS: number = 30

  static load(): VoiceDeploymentConfig {
    const relayUrl: string = VoiceDeployment.required(VoiceDeploymentKeys.RELAY_URL_KEY, '语音 relay 地址')
    if (!(relayUrl.startsWith('ws://') || relayUrl.startsWith('wss://'))) {
      throw new Error('语音 relay 地址必须是 ws:// 或 wss://')
    }
    if (relayUrl.indexOf('?') >= 0 || relayUrl.indexOf('#') >= 0) {
      throw new Error('语音 relay 地址不允许包含 query 或 fragment')
    }
    const host: string = VoiceDeployment.hostOf(relayUrl)
    if (host.length === 0) {
      throw new Error('语音 relay 地址缺少主机名')
    }
    const tunneled: boolean = VoiceDeployment.tunneledRelay()
    if (!tunneled && (host === '127.0.0.1' || host === 'localhost' || host === '::1' || host === '[::1]')) {
      throw new Error('语音 relay 必须指向现场电脑的局域网地址，不能使用平板自身的环回地址')
    }

    const relayToken: string = VoiceDeployment.required(VoiceDeploymentKeys.RELAY_TOKEN_KEY, '语音 relay 局域网令牌')
    if (relayToken.length < VoiceDeployment.MIN_RELAY_TOKEN_LENGTH) {
      throw new Error('语音 relay 局域网令牌长度必须不少于 ' +
        VoiceDeployment.MIN_RELAY_TOKEN_LENGTH.toString() + ' 个字符')
    }

    return {
      relayUrl: relayUrl,
      relayToken: relayToken,
      commandTimeoutSeconds: VoiceDeployment.timeoutSeconds(),
      manualWakeEnabled: VoiceDeployment.manualWakeEnabled()
    }
  }

  // hdc 反向隧道（rport）部署开关：默认为 false，即环回地址一律拒绝。
  // 只有部署层显式注入 'true' 时，才允许 relay 地址落在平板自身的环回地址上。
  private static tunneledRelay(): boolean {
    return VoiceDeployment.optional(VoiceDeploymentKeys.TUNNELED_RELAY_KEY, 'false').toLowerCase() === 'true'
  }

  private static hostOf(url: string): string {
    const separator: number = url.indexOf('://')
    if (separator < 0) {
      return ''
    }
    let rest: string = url.slice(separator + 3)
    const slash: number = rest.indexOf('/')
    if (slash >= 0) {
      rest = rest.slice(0, slash)
    }
    const colon: number = rest.lastIndexOf(':')
    if (colon > 0) {
      rest = rest.slice(0, colon)
    }
    return rest.trim().toLowerCase()
  }

  private static timeoutSeconds(): number {
    const raw: string = VoiceDeployment.optional(VoiceDeploymentKeys.TIMEOUT_SECONDS_KEY, '')
    if (raw.length === 0) {
      return VoiceDeployment.DEFAULT_TIMEOUT_SECONDS
    }
    if (!/^[0-9]+$/.test(raw)) {
      throw new Error('语音识别超时必须是整数秒（' +
        VoiceDeployment.MIN_TIMEOUT_SECONDS.toString() + '-' +
        VoiceDeployment.MAX_TIMEOUT_SECONDS.toString() + '）')
    }
    const value: number = parseInt(raw, 10)
    if (value < VoiceDeployment.MIN_TIMEOUT_SECONDS || value > VoiceDeployment.MAX_TIMEOUT_SECONDS) {
      throw new Error('语音识别超时必须在 ' +
        VoiceDeployment.MIN_TIMEOUT_SECONDS.toString() + '-' +
        VoiceDeployment.MAX_TIMEOUT_SECONDS.toString() + ' 秒之间')
    }
    return value
  }

  // 手动唤醒是当前唯一可用的唤醒路径（native KWS 桥未构建/未验证），
  // 因此缺失时默认开启，但它始终是“显式按键触发”，不会静默监听麦克风。
  private static manualWakeEnabled(): boolean {
    const raw: string = VoiceDeployment.optional(VoiceDeploymentKeys.MANUAL_WAKE_KEY, 'true')
    return raw.toLowerCase() !== 'false'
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
