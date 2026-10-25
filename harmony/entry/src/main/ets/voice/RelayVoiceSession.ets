// RelayVoiceSession.ets —— 平板独立会话编排：端侧 Native KWS + 唤醒后云端 SIS ASR/TTS。
//
// 架构职责：
//   1. 麦克风由本模块常驻启动；
//   2. WAIT_WAKE 阶段：麦克风 PCM 仅在本机内存喂给 NativeKwsWakeWordDetector，绝不上云、绝不上电脑；
//   3. 本地命中「小星」后，进入 COMMAND_ASR 阶段：连接电脑 relay，开启华为 SIS ASR，PCM 开始上传；
//   4. 识别出最终指令文本后收口 ASR，文本提交 Agent；
//   5. 播报期间暂停麦克风防回声，播报完成后自动回到 WAIT_WAKE 阶段继续监听。

import { common } from '@kit.AbilityKit'
import { CommandRecognizer, WakeWordDetector } from './VoiceController'
import { MicrophonePermission } from './MicrophonePermission'
import { MicrophoneSource } from './MicrophoneSource'
import { RelayAsrCallbacks, RelayAsrClient } from './RelayAsrClient'
import { SpeakerOutput } from './SpeakerOutput'
import { VoiceDeployment, VoiceDeploymentConfig } from './VoiceDeployment'
import { NativeKwsWakeWordDetector } from './NativeKwsWakeWordDetector'

type WakeHandler = (keyword: string) => void
type InterimHandler = (text: string) => void
type FinalHandler = (text: string) => void
type ErrorHandler = (detail: string) => void

enum SessionPhase {
  IDLE = 'IDLE',
  WAIT_WAKE = 'WAIT_WAKE',
  COMMAND_ASR = 'COMMAND_ASR',
  SPEAKING = 'SPEAKING'
}

export class RelayVoiceSession {
  private readonly context: common.Context
  private readonly microphone: MicrophoneSource = new MicrophoneSource()
  private readonly nativeKws: NativeKwsWakeWordDetector
  private readonly relay: RelayAsrClient = new RelayAsrClient()
  private readonly speaker: SpeakerOutput = new SpeakerOutput()
  private phase: SessionPhase = SessionPhase.IDLE
  private running: boolean = false
  private wakeHandler: WakeHandler | null = null
  private wakeError: ErrorHandler | null = null
  private interimHandler: InterimHandler | null = null
  private finalHandler: FinalHandler | null = null
  private commandError: ErrorHandler | null = null
  private noticeHandler: (detail: string) => void = () => {}
  private manualWakeQueued: boolean = false
  private wakeOpening: boolean = false

  constructor(context: common.Context) {
    this.context = context
    this.nativeKws = new NativeKwsWakeWordDetector(context)
    this.speaker.setReporter((detail: string) => { this.noticeHandler(detail) })
  }

  // ---------- 适配 WakeWordDetector ----------

  armWake(onWake: WakeHandler, onError: ErrorHandler): void {
    this.wakeHandler = onWake
    this.wakeError = onError
    this.ensureSessionStarted(onError)
  }

  disarmWake(): void {
    this.wakeHandler = null
    this.wakeError = null
    this.nativeKws.stop()
    if (this.phase === SessionPhase.WAIT_WAKE) {
      this.phase = SessionPhase.IDLE
    }
  }

  // The presentation button must cross the exact same session boundary as a
  // native KWS hit. Calling VoiceController.onWakeWord directly would arm its
  // recognizer but leave this session in WAIT_WAKE, so no PCM reached SIS.
  triggerManualWake(): void {
    // On a cold start VoiceController has already transitioned its UI state,
    // but microphone permission/KWS initialisation is still asynchronous. Keep
    // this explicit button request until the session reaches WAIT_WAKE instead
    // of silently dropping it before `running` flips true.
    if (!this.running) {
      this.manualWakeQueued = true
      return
    }
    if (this.phase !== SessionPhase.WAIT_WAKE) {
      return
    }
    void this.handleWakeHit()
  }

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
    if (this.phase === SessionPhase.COMMAND_ASR) {
      this.phase = SessionPhase.WAIT_WAKE
      this.nativeKws.start(() => { this.handleWakeHit() }, (err: string) => { this.reportError(err) })
    }
  }

  // ---------- 播报 ----------

  speak(text: string): void {
    if (text.trim().length === 0) {
      return
    }
    this.relay.speak(text.trim())
  }

  isSpeaking(): boolean {
    return this.phase === SessionPhase.SPEAKING
  }

  // ---------- 生命周期 ----------

  async close(): Promise<void> {
    this.running = false
    this.phase = SessionPhase.IDLE
    this.disarmWake()
    this.disarmCommand()
    await this.microphone.stop()
    await this.speaker.release()
    await this.relay.close()
  }

  isOpen(): boolean {
    return this.running
  }

  private reportError(detail: string): void {
    if (this.commandError !== null) {
      this.commandError(detail)
      return
    }
    if (this.wakeError !== null) {
      this.wakeError(detail)
    }
  }

  private async ensureSessionStarted(onError: ErrorHandler): Promise<void> {
    if (this.running) {
      this.phase = SessionPhase.WAIT_WAKE
      this.nativeKws.start(() => { this.handleWakeHit() }, onError)
      return
    }

    let config: VoiceDeploymentConfig
    try {
      config = VoiceDeployment.load()
    } catch (error) {
      onError((error as Error).message)
      return
    }

    const granted: boolean = await MicrophonePermission.ensureGranted(this.context)
    if (!granted) {
      onError('未获得麦克风权限，语音识别不可用')
      return
    }

    // 预热初始化本地 KWS 模型
    try {
      await this.nativeKws.ensureInitialized()
    } catch (error) {
      onError(`端侧唤醒词模型加载失败: ${(error as Error).message}`)
      return
    }

    const callbacks: RelayAsrCallbacks = {
      onInterim: (text: string) => {
        if (this.interimHandler !== null) {
          this.interimHandler(text)
        }
      },
      onFinal: (text: string) => {
        this.relay.finish()
        this.phase = SessionPhase.WAIT_WAKE
        // 重新武装端侧唤醒
        this.nativeKws.start(() => { this.handleWakeHit() }, (err: string) => { this.reportError(err) })
        if (this.finalHandler !== null) {
          this.finalHandler(text)
        }
      },
      onAudioBegin: (playbackId: string) => {
        this.phase = SessionPhase.SPEAKING
        // 先同步建好缓冲并确认 relay，后续 PCM 即使早于 AudioRenderer 创建
        // 也不会丢失；再停止麦克风避免扬声器回声自循环。
        this.speaker.prepare()
        this.relay.audioReady(playbackId)
        this.microphone.stop().then(() => {
          return this.speaker.begin()
        }).catch((error: Error) => {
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
          this.phase = SessionPhase.WAIT_WAKE
          this.nativeKws.start(() => { this.handleWakeHit() }, (err: string) => { this.reportError(err) })
        }).catch((error: Error) => {
          this.reportError('语音播报结束异常：' + error.message)
        })
      },
      onNotice: (detail: string) => {
        this.noticeHandler(detail)
      },
      onError: (detail: string) => {
        this.noticeHandler(detail)
      }
    }

    // 连接 relay（后台维持通道）
    try {
      await this.relay.connect(config, callbacks)
    } catch (err) {
      this.noticeHandler('电脑服务未连接，将在唤醒后自动重试')
    }

    // 启动麦克风
    try {
      await this.microphone.start(
        (frame: ArrayBuffer) => {
          this.dispatchAudioFrame(frame)
        },
        (detail: string) => {
          onError(detail)
        }
      )
    } catch (error) {
      onError((error as Error).message)
      return
    }

    this.running = true
    this.phase = SessionPhase.WAIT_WAKE
    this.nativeKws.start(() => { this.handleWakeHit() }, onError)
    if (this.manualWakeQueued) {
      this.manualWakeQueued = false
      this.triggerManualWake()
    }
  }

  /**
   * 一只麦克风、两个消费者的核心分流逻辑：
   * 在 WAIT_WAKE 时仅喂给端侧 Native KWS，绝不发给 relay；
   * 在 COMMAND_ASR 时才发给 relay。
   */
  private dispatchAudioFrame(frame: ArrayBuffer): void {
    if (this.phase === SessionPhase.WAIT_WAKE) {
      this.nativeKws.feedPcm(frame)
      return
    }
    if (this.phase === SessionPhase.COMMAND_ASR) {
      this.relay.sendPcm(frame)
      return
    }
  }

  /**
   * 端侧 Native KWS 命中「小星小星」/「小星」
   */
  private async handleWakeHit(): Promise<void> {
    // Native KWS and the visible fallback can race.  Accept exactly one hit
    // while opening a cloud ASR session so a second event cannot tear down the
    // freshly armed command channel.
    if (!this.running || this.phase !== SessionPhase.WAIT_WAKE || this.wakeOpening) {
      return
    }
    this.wakeOpening = true
    this.phase = SessionPhase.COMMAND_ASR
    this.nativeKws.stop()

    // 确保连接已建立并开始指令 ASR 会话
    let connected: boolean = false
    try {
      connected = await this.relay.ensureConnected()
    } catch (_error) {
      connected = false
    }
    if (!connected) {
      this.noticeHandler('电脑语音服务不可用，请检查电脑 IP 设置')
      this.phase = SessionPhase.WAIT_WAKE
      this.nativeKws.start(() => { this.handleWakeHit() }, (err: string) => { this.reportError(err) })
      this.wakeOpening = false
      return
    }
    this.relay.startCommand()
    this.wakeOpening = false

    if (this.wakeHandler !== null) {
      this.wakeHandler('小星小星')
    }
  }

  private async resumeMicrophone(): Promise<void> {
    if (!this.running || this.microphone.isRunning()) {
      return
    }
    try {
      await this.microphone.start(
        (frame: ArrayBuffer) => {
          this.dispatchAudioFrame(frame)
        },
        (detail: string) => {
          this.reportError(detail)
        }
      )
    } catch (error) {
      this.reportError('恢复麦克风失败：' + (error as Error).message)
    }
  }
}

// ---------- VoiceController 适配器 ----------

export class RelayWakeWordDetector implements WakeWordDetector {
  private readonly session: RelayVoiceSession

  constructor(session: RelayVoiceSession) {
    this.session = session
  }

  start(onWake: () => void, onError: (detail: string) => void): void {
    this.session.armWake((_keyword: string) => {
      onWake()
    }, onError)
  }

  stop(): void {
    this.session.disarmWake()
  }

  trigger(): void {
    this.session.triggerManualWake()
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
