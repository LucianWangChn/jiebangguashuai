// RelayVoiceSession.ets —— 「小星」的平板侧会话：一次连接覆盖唤醒、识别与播报。
//
// 分工：
//   电脑侧 voice.relay 用本地小模型听「小星」；唤醒后才开华为云 ASR。
//   平板连续上传 16 kHz PCM、把最终文本交给 Product Agent、播放回传的语音。
//
// 决赛交互：
//   「小星小星」命中后，小星立即播报「我在。」；播报期间暂停麦克风，避免扬声器回声
//   被云端 ASR 当作下一条用户指令。播报结束后自动恢复麦克风，继续同一连接听指令。
//   任务回答播报也使用同一套“播报时停麦、播报后恢复”机制。

import { common } from '@kit.AbilityKit'
import { CommandRecognizer, WakeWordDetector } from './VoiceController'
import { MicrophonePermission } from './MicrophonePermission'
import { MicrophoneSource } from './MicrophoneSource'
import { RelayAsrCallbacks, RelayAsrClient } from './RelayAsrClient'
import { SpeakerOutput } from './SpeakerOutput'
import { VoiceDeployment, VoiceDeploymentConfig } from './VoiceDeployment'

type WakeHandler = (keyword: string) => void
type InterimHandler = (text: string) => void
type FinalHandler = (text: string) => void
type ErrorHandler = (detail: string) => void

export class RelayVoiceSession {
  private readonly context: common.Context
  private readonly microphone: MicrophoneSource = new MicrophoneSource()
  private readonly relay: RelayAsrClient = new RelayAsrClient()
  private readonly speaker: SpeakerOutput = new SpeakerOutput()
  private open: boolean = false
  private starting: boolean = false
  private speaking: boolean = false
  private wakeHandler: WakeHandler | null = null
  private wakeError: ErrorHandler | null = null
  private listeningHandler: (keyword: string, mode: string) => void = () => {}
  private noticeHandler: (detail: string) => void = () => {}
  private interimHandler: InterimHandler | null = null
  private finalHandler: FinalHandler | null = null
  private commandError: ErrorHandler | null = null

  constructor(context: common.Context) {
    this.context = context
    this.speaker.setReporter((detail: string) => { this.noticeHandler(detail) })
  }

  // ---------- 适配 WakeWordDetector ----------

  armWake(
    onWake: WakeHandler,
    onError: ErrorHandler,
    onListening?: (keyword: string, mode: string) => void
  ): void {
    this.wakeHandler = onWake
    this.wakeError = onError
    if (onListening !== undefined) {
      this.listeningHandler = onListening
    }
    this.ensureOpen(onError)
  }

  disarmWake(): void {
    this.wakeHandler = null
    this.wakeError = null
  }

  // 云端自愈类通知（ASR 掉线等）：只上报，不影响状态机。
  setNoticeHandler(handler: (detail: string) => void): void {
    this.noticeHandler = handler
  }

  // ---------- 适配 CommandRecognizer ----------

  armCommand(onInterim: InterimHandler, onFinal: FinalHandler, onError: ErrorHandler): void {
    this.interimHandler = onInterim
    this.finalHandler = onFinal
    this.commandError = onError
  }

  disarmCommand(): void {
    this.interimHandler = null
    this.finalHandler = null
    this.commandError = null
  }

  // 回到“等待唤醒词”阶段：告诉 relay 结束当前指令并重新开始听唤醒词。
  async restartWakePhase(): Promise<void> {
    if (this.open && this.wakeHandler !== null) {
      this.relay.finish()
    }
  }

  // ---------- 播报 ----------

  speak(text: string): void {
    if (!this.open || text.trim().length === 0) {
      return
    }
    this.relay.speak(text.trim())
  }

  isSpeaking(): boolean {
    return this.speaking
  }

  // ---------- 生命周期 ----------

  async close(): Promise<void> {
    this.disarmWake()
    this.disarmCommand()
    this.open = false
    this.starting = false
    this.speaking = false
    await this.microphone.stop()
    await this.speaker.release()
    await this.relay.close()
  }

  isOpen(): boolean {
    return this.open
  }

  private reportError(detail: string): void {
    const command: ErrorHandler | null = this.commandError
    if (command !== null) {
      command(detail)
      return
    }
    const wake: ErrorHandler | null = this.wakeError
    if (wake !== null) {
      wake(detail)
    }
  }

  private ensureOpen(onError: ErrorHandler): void {
    if (this.open || this.starting) {
      this.restartWakePhase()
      return
    }
    this.starting = true
    this.begin(onError)
  }

  private async startMicrophone(onError: ErrorHandler): Promise<void> {
    await this.microphone.start(
      (frame: ArrayBuffer) => {
        this.relay.sendPcm(frame)
      },
      (detail: string) => {
        onError(detail)
      }
    )
  }

  private async resumeMicrophone(): Promise<void> {
    if (!this.open || this.microphone.isRunning()) {
      return
    }
    try {
      await this.startMicrophone((detail: string) => { this.reportError(detail) })
    } catch (error) {
      this.reportError('语音播报后恢复麦克风失败：' + (error as Error).message)
    }
  }

  private async begin(onError: ErrorHandler): Promise<void> {
    let config: VoiceDeploymentConfig
    try {
      config = VoiceDeployment.load()
    } catch (error) {
      this.starting = false
      onError((error as Error).message)
      return
    }

    const granted: boolean = await MicrophonePermission.ensureGranted(this.context)
    if (!granted) {
      this.starting = false
      onError('未获得麦克风权限，语音识别不可用')
      return
    }

    const callbacks: RelayAsrCallbacks = {
      onListening: (keyword: string, mode: string) => {
        this.listeningHandler(keyword, mode)
      },
      onWake: (keyword: string) => {
        const handler: WakeHandler | null = this.wakeHandler
        if (handler !== null) {
          // 决赛固定唤醒确认。TTS 已由 start_finals_real.ps1 预热，因此正常情况下立即回传缓存 PCM。
          // 先发播报请求，再推进 VoiceController 到指令阶段；AudioBegin 会暂停麦克风防止自激回声。
          this.speak('我在。')
          handler(keyword)
        }
      },
      onInterim: (text: string) => {
        const handler: InterimHandler | null = this.interimHandler
        if (handler !== null) {
          handler(text)
        }
      },
      onFinal: (text: string) => {
        const handler: FinalHandler | null = this.finalHandler
        if (handler !== null) {
          handler(text)
          return
        }
        const errorHandler: ErrorHandler | null = this.commandError
        if (errorHandler !== null) {
          errorHandler('识别结果到达时已不在指令阶段')
        }
      },
      onAudioBegin: () => {
        this.speaking = true
        // 先停麦，再开始扬声器。这样「我在」和后续回答不会被平板自己的麦克风重新送回 ASR。
        this.microphone.stop().then(() => {
          return this.speaker.begin()
        }).catch((error: Error) => {
          this.speaking = false
          this.reportError('语音播报启动失败：' + error.message)
        })
      },
      onAudio: (pcm: ArrayBuffer) => {
        this.speaker.push(pcm)
      },
      onAudioEnd: () => {
        this.speaker.end().then(() => {
          return this.resumeMicrophone()
        }).then(() => {
          this.speaking = false
        }).catch((error: Error) => {
          this.speaking = false
          this.reportError('语音播报结束异常：' + error.message)
        })
      },
      onNotice: (detail: string) => {
        this.noticeHandler(detail)
      },
      onError: (detail: string) => {
        const wake: ErrorHandler | null = this.wakeError
        const command: ErrorHandler | null = this.commandError
        if (command !== null) {
          command(detail)
          return
        }
        if (wake !== null) {
          wake(detail)
        }
      }
    }

    try {
      await this.relay.connect(config, callbacks)
    } catch (error) {
      this.starting = false
      onError((error as Error).message)
      return
    }

    try {
      await this.startMicrophone(onError)
    } catch (error) {
      this.starting = false
      onError((error as Error).message)
      return
    }

    this.starting = false
    this.open = true
  }
}

// ---------- VoiceController 适配器 ----------

export class RelayWakeWordDetector implements WakeWordDetector {
  private readonly session: RelayVoiceSession
  private readonly onListening: (keyword: string, mode: string) => void

  constructor(session: RelayVoiceSession, onListening?: (keyword: string, mode: string) => void) {
    this.session = session
    this.onListening = onListening === undefined ? (keyword: string, mode: string) => {} : onListening
  }

  start(onWake: () => void, onError: (detail: string) => void): void {
    this.session.armWake((keyword: string) => {
      onWake()
    }, onError, this.onListening)
  }

  stop(): void {
    this.session.disarmWake()
  }
}

export class RelayCommandRecognizer implements CommandRecognizer {
  private readonly session: RelayVoiceSession

  constructor(session: RelayVoiceSession) {
    this.session = session
  }

  start(
    onInterim: (text: string) => void,
    onFinal: (text: string) => void,
    onError: (detail: string) => void
  ): void {
    this.session.armCommand(onInterim, onFinal, onError)
  }

  stop(): void {
    this.session.disarmCommand()
  }
}
