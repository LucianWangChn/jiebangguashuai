// MicrophoneCommandRecognizer.ets —— 唤醒后的「麦克风 + relay」识别实现。
//
// 顺序固定：部署配置 → 麦克风授权 → 连接 relay（发送 start）→ 采集并上传 PCM → 最终文本。
// 任何一步失败都释放全部资源并把明确错误交给 VoiceController，绝不静默继续。
// 音频只在本地唤醒（手动或未来的 native KWS）之后采集；未唤醒时不打开麦克风。

import { common } from '@kit.AbilityKit'
import { CommandRecognizer } from './VoiceController'
import { MicrophonePermission } from './MicrophonePermission'
import { MicrophoneSource } from './MicrophoneSource'
import { RelayAsrCallbacks, RelayAsrClient } from './RelayAsrClient'
import { VoiceDeployment, VoiceDeploymentConfig } from './VoiceDeployment'

export class MicrophoneCommandRecognizer implements CommandRecognizer {
  private readonly context: common.Context
  private readonly microphone: MicrophoneSource = new MicrophoneSource()
  private readonly relay: RelayAsrClient = new RelayAsrClient()
  private timeoutTimer: number = -1
  private active: boolean = false

  constructor(context: common.Context) {
    this.context = context
  }

  start(
    onInterim: (text: string) => void,
    onFinal: (text: string) => void,
    onError: (detail: string) => void
  ): void {
    if (this.active) {
      return
    }
    this.active = true
    this.begin(onInterim, onFinal, onError)
  }

  stop(): void {
    this.active = false
    this.clearTimeout()
    this.relay.finish()
    this.releaseResources()
  }

  private async begin(
    onInterim: (text: string) => void,
    onFinal: (text: string) => void,
    onError: (detail: string) => void
  ): Promise<void> {
    let config: VoiceDeploymentConfig
    try {
      config = VoiceDeployment.load()
    } catch (error) {
      this.abort(onError, (error as Error).message)
      return
    }

    const granted: boolean = await MicrophonePermission.ensureGranted(this.context)
    if (!granted) {
      this.abort(onError, '未获得麦克风权限，语音识别不可用')
      return
    }
    if (!this.active) {
      return
    }

    const callbacks: RelayAsrCallbacks = {
      onInterim: (text: string) => {
        if (this.active) {
          onInterim(text)
        }
      },
      onFinal: (text: string) => {
        this.active = false
        this.clearTimeout()
        this.releaseResources()
        onFinal(text)
      },
      onError: (detail: string) => {
        this.abort(onError, detail)
      }
    }

    try {
      await this.relay.connect(config, callbacks)
    } catch (error) {
      this.abort(onError, (error as Error).message)
      return
    }
    if (!this.active) {
      return
    }

    await this.microphone.start(
      (frame: ArrayBuffer) => {
        this.relay.sendPcm(frame)
      },
      (detail: string) => {
        this.abort(onError, detail)
      }
    )
    if (!this.active) {
      return
    }

    this.timeoutTimer = setTimeout(() => {
      this.abort(onError, '识别超时（' + config.commandTimeoutSeconds.toString() + ' 秒内未获得最终文本）')
    }, config.commandTimeoutSeconds * 1000)
  }

  private abort(onError: (detail: string) => void, detail: string): void {
    const wasActive: boolean = this.active
    this.active = false
    this.clearTimeout()
    this.releaseResources()
    if (wasActive) {
      onError(detail)
    }
  }

  private clearTimeout(): void {
    if (this.timeoutTimer >= 0) {
      clearTimeout(this.timeoutTimer)
      this.timeoutTimer = -1
    }
  }

  private releaseResources(): void {
    this.microphone.stop()
    this.relay.close()
  }
}
