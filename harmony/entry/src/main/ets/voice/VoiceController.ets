// Voice state machine shared by the future native KWS implementation and the
// current explicitly labelled mock input. It has no cloud credential, direct
// device command, Gateway endpoint, or WebSocket dependency.

export enum VoiceState {
  IDLE = 'IDLE',
  LISTENING_WAKEWORD = 'LISTENING_WAKEWORD',
  AWAKE = 'AWAKE',
  LISTENING_COMMAND = 'LISTENING_COMMAND',
  RECOGNIZING = 'RECOGNIZING',
  DISPATCHING = 'DISPATCHING',
  ERROR = 'ERROR'
}

export interface WakeWordDetector {
  start(onWake: () => void, onError: (detail: string) => void): void
  stop(): void
  // A visible fallback may ask its real detector adapter to emit a wake hit.
  // The adapter owns any transport/session transition required before onWake.
  trigger?(): void
}

export interface CommandRecognizer {
  start(
    onInterim: (text: string) => void,
    onFinal: (text: string) => void,
    onError: (detail: string) => void
  ): void
  stop(): void
}

export interface VoiceCommandDispatcher {
  dispatch(text: string): Promise<void>
}

export interface VoiceStateSink {
  onVoiceState(state: VoiceState, detail: string): void
}

export class VoiceController {
  private state: VoiceState = VoiceState.IDLE
  private readonly wakeWordDetector: WakeWordDetector
  private readonly commandRecognizer: CommandRecognizer
  private readonly dispatcher: VoiceCommandDispatcher
  private readonly sink: VoiceStateSink

  constructor(
    wakeWordDetector: WakeWordDetector,
    commandRecognizer: CommandRecognizer,
    dispatcher: VoiceCommandDispatcher,
    sink: VoiceStateSink
  ) {
    this.wakeWordDetector = wakeWordDetector
    this.commandRecognizer = commandRecognizer
    this.dispatcher = dispatcher
    this.sink = sink
  }

  start(): void {
    if (this.state === VoiceState.LISTENING_WAKEWORD) {
      return
    }
    this.commandRecognizer.stop()
    this.wakeWordDetector.start(
      () => { this.onWakeWord() },
      (detail: string) => { this.fail('KWS: ' + detail) }
    )
    this.transition(VoiceState.LISTENING_WAKEWORD, '本地等待唤醒词；未上传音频')
  }

  stop(): void {
    this.wakeWordDetector.stop()
    this.commandRecognizer.stop()
    this.transition(VoiceState.IDLE, '语音已停止')
  }

  // This explicit seam is for the labelled Harmony demonstration backend only.
  // A production native KWS bridge calls the same internal state transition.
  simulateWakeWord(): void {
    if (this.state !== VoiceState.LISTENING_WAKEWORD) {
      return
    }
    if (this.wakeWordDetector.trigger !== undefined) {
      this.wakeWordDetector.trigger()
      return
    }
    this.onWakeWord()
  }

  // This explicit seam is for the labelled Harmony demonstration backend only.
  simulateFinalText(text: string): void {
    this.onFinalText(text)
  }

  private onWakeWord(): void {
    if (this.state !== VoiceState.LISTENING_WAKEWORD) {
      return
    }
    this.wakeWordDetector.stop()
    this.transition(VoiceState.AWAKE, '已本地唤醒，准备识别指令')
    this.commandRecognizer.start(
      (text: string) => { this.onInterimText(text) },
      (text: string) => { this.onFinalText(text) },
      (detail: string) => { this.fail('ASR: ' + detail) }
    )
    this.transition(VoiceState.LISTENING_COMMAND, '正在聆听指令')
  }

  private onInterimText(text: string): void {
    if (this.state !== VoiceState.LISTENING_COMMAND && this.state !== VoiceState.RECOGNIZING) {
      return
    }
    this.transition(VoiceState.RECOGNIZING, text.trim().length > 0 ? text : '正在识别')
  }

  private onFinalText(text: string): void {
    const normalized: string = text.trim()
    if (this.state !== VoiceState.LISTENING_COMMAND && this.state !== VoiceState.RECOGNIZING) {
      return
    }
    if (normalized.length === 0) {
      this.fail('未得到有效指令文本')
      return
    }
    this.commandRecognizer.stop()
    this.transition(VoiceState.DISPATCHING, normalized)
    this.dispatcher.dispatch(normalized)
      .then(() => { this.start() })
      .catch((error: Error) => {
        // A previous task can still be settling.  That must not leave the
        // microphone button in ERROR and require an app restart; recover to
        // the normal local wake state and make the reason visible instead.
        this.start()
        this.sink.onVoiceState(VoiceState.LISTENING_WAKEWORD,
          '指令未提交：' + error.message + '；可再次唤醒后重试')
      })
  }

  private fail(detail: string): void {
    this.wakeWordDetector.stop()
    this.commandRecognizer.stop()
    this.transition(VoiceState.ERROR, detail)
  }

  private transition(next: VoiceState, detail: string): void {
    this.state = next
    this.sink.onVoiceState(next, detail)
  }
}

// Mock adapters have no audio, network, or device side effect. The Harmony
// page calls the controller's explicit simulate* methods only in demo mode.
export class MockWakeWordDetector implements WakeWordDetector {
  start(_onWake: () => void, _onError: (detail: string) => void): void {}

  stop(): void {}
}

export class MockCommandRecognizer implements CommandRecognizer {
  start(
    _onInterim: (text: string) => void,
    _onFinal: (text: string) => void,
    _onError: (detail: string) => void
  ): void {}

  stop(): void {}
}

export class DelegatingVoiceCommandDispatcher implements VoiceCommandDispatcher {
  private readonly handler: (text: string) => Promise<void>

  constructor(handler: (text: string) => Promise<void>) {
    this.handler = handler
  }

  dispatch(text: string): Promise<void> {
    return this.handler(text)
  }
}

export class CallbackVoiceStateSink implements VoiceStateSink {
  private readonly handler: (state: VoiceState, detail: string) => void

  constructor(handler: (state: VoiceState, detail: string) => void) {
    this.handler = handler
  }

  onVoiceState(state: VoiceState, detail: string): void {
    this.handler(state, detail)
  }
}
