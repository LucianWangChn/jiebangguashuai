// WakeWordDetectors.ets —— 唤醒适配器。
//
// 目标分层（见 voice/README.md）是 ArkTS VoiceController → N-API → arm64 native KWS。
// 该 native 桥尚未构建、也未在目标平板验证，因此这里只提供两个诚实的实现：
//   1. UnavailableKwsWakeWordDetector：原生 KWS 不可用时立即 fail closed，
//      把明确原因交给状态机——绝不静默退化成“总是唤醒”或暗中常开麦克风；
//   2. ManualWakeWordDetector：现场/回归用的显式手动唤醒，只有 UI 明确按键才触发，
//      它不监听麦克风、不识别唤醒词，界面必须标注为“手动唤醒”。
// 未来的 native 桥只需实现同一个 WakeWordDetector 接口，无需改动 VoiceController。

import { WakeWordDetector } from './VoiceController'

export class UnavailableKwsWakeWordDetector implements WakeWordDetector {
  private readonly reason: string

  constructor(reason: string) {
    this.reason = reason
  }

  start(_onWake: () => void, onError: (detail: string) => void): void {
    onError(this.reason)
  }

  stop(): void {
  }
}

export class ManualWakeWordDetector implements WakeWordDetector {
  private handler: (() => void) | null = null
  private armed: boolean = false

  start(onWake: () => void, _onError: (detail: string) => void): void {
    this.handler = onWake
    this.armed = true
  }

  stop(): void {
    this.handler = null
    this.armed = false
  }

  isArmed(): boolean {
    return this.armed
  }

  // 只有处于等待唤醒状态时才接受一次触发；返回是否真的触发了唤醒。
  trigger(): boolean {
    const handler: (() => void) | null = this.handler
    if (!this.armed || handler === null) {
      return false
    }
    this.handler = null
    this.armed = false
    handler()
    return true
  }
}
