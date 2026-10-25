// RelayAsrClient.ets —— 平板到现场电脑 voice.relay 的受鉴权 WebSocket 客户端。
//
// 架构角色：
//   在平板本地 Native KWS 命中「小星」后，建立与电脑 relay 的指令会话；
//   负责将唤醒后的麦克风 16 kHz PCM 推送至 relay 进行华为云 SIS 实时 ASR；
//   接收云端 ASR 识别结果（interim / final），以及接收 relay 回传的 TTS 语音 PCM。
//   在本地等待唤醒阶段，绝不发送 PCM 数据。

import webSocket from '@ohos.net.webSocket'
import { BusinessError } from '@kit.BasicServicesKit'
import { VoiceDeploymentConfig } from './VoiceDeployment'

interface RelayAsrEvent {
  type: string
  playback_id?: string
  text?: string
  final?: boolean
  error?: string
  event?: string
  sample_rate?: number
  channels?: number
  format?: string
  bytes?: number
}

export interface RelayAsrCallbacks {
  onInterim: (text: string) => void
  onFinal: (text: string) => void
  onAudioBegin?: (playbackId: string) => void
  onAudio?: (pcm: ArrayBuffer) => void
  onAudioEnd?: () => void
  onNotice?: (detail: string) => void
  onError: (detail: string) => void
}

interface RelaySpeakCommand {
  type: string
  text: string
}

export class RelayAsrClient {
  private socket: webSocket.WebSocket | null = null
  private connected: boolean = false
  private terminal: boolean = false
  private currentConfig: VoiceDeploymentConfig | null = null
  private currentCallbacks: RelayAsrCallbacks | null = null

  async connect(config: VoiceDeploymentConfig, callbacks: RelayAsrCallbacks): Promise<void> {
    this.currentConfig = config
    this.currentCallbacks = callbacks
    this.terminal = false

    if (this.connected && this.socket !== null) {
      return
    }

    return new Promise<void>((resolve: () => void, reject: (error: Error) => void) => {
      const socket: webSocket.WebSocket = webSocket.createWebSocket()
      this.socket = socket
      this.connected = false

      const options: webSocket.WebSocketRequestOptions = {
        header: { Authorization: 'Bearer ' + config.relayToken }
      }

      socket.on('open', () => {
        this.connected = true
        this.terminal = false
        resolve()
      })

      socket.on('message', (error: BusinessError, value: string | ArrayBuffer) => {
        if (typeof value !== 'string') {
          if (callbacks.onAudio !== undefined) {
            callbacks.onAudio(value)
          }
          return
        }
        this.handleMessage(value, callbacks)
      })

      socket.on('close', () => {
        this.connected = false
      })

      socket.on('error', (error: BusinessError) => {
        this.connected = false
        // 不将 terminal 永久置死，允许下次唤醒自动重试连接
        if (callbacks.onNotice !== undefined) {
          callbacks.onNotice('电脑语音服务未连接或已断开')
        }
      })

      socket.connect(config.relayUrl, options, (error: BusinessError) => {
        if (RelayAsrClient.failed(error)) {
          this.connected = false
          reject(new Error('无法连接语音 relay: ' + config.relayUrl))
        }
      })
    })
  }

  isConnected(): boolean {
    return this.connected && this.socket !== null
  }

  async ensureConnected(): Promise<boolean> {
    if (this.isConnected()) {
      return true
    }
    if (this.currentConfig !== null && this.currentCallbacks !== null) {
      try {
        await this.connect(this.currentConfig, this.currentCallbacks)
        return true
      } catch (err) {
        return false
      }
    }
    return false
  }

  startCommand(): void {
    this.sendText('{"type":"start"}')
  }

  sendPcm(frame: ArrayBuffer): void {
    const socket: webSocket.WebSocket | null = this.socket
    if (socket === null || !this.connected || this.terminal) {
      return
    }
    socket.send(frame, (_error: BusinessError) => {})
  }

  finish(): void {
    this.sendText('{"type":"end"}')
  }

  speak(text: string): void {
    const command: RelaySpeakCommand = { type: 'speak', text: text }
    this.sendText(JSON.stringify(command))
  }

  audioReady(playbackId: string): void {
    if (playbackId.trim().length === 0) {
      return
    }
    this.sendText(JSON.stringify({ type: 'audio_ready', playback_id: playbackId }))
  }

  async close(): Promise<void> {
    this.connected = false
    const socket: webSocket.WebSocket | null = this.socket
    this.socket = null
    if (socket === null) {
      return
    }
    try {
      socket.off('open')
      socket.off('message')
      socket.off('close')
      socket.off('error')
    } catch (_error) {}
    try {
      await socket.close()
    } catch (_error) {}
  }

  private sendText(payload: string): void {
    const socket: webSocket.WebSocket | null = this.socket
    if (socket === null || !this.connected || this.terminal) {
      return
    }
    socket.send(payload, (_error: BusinessError) => {})
  }

  private handleMessage(raw: string, callbacks: RelayAsrCallbacks): void {
    let event: RelayAsrEvent
    try {
      event = JSON.parse(raw) as RelayAsrEvent
    } catch (error) {
      return
    }
    const type: string = event.type === undefined ? '' : event.type

    if (type === 'audio_begin') {
      if (callbacks.onAudioBegin !== undefined) {
        callbacks.onAudioBegin(event.playback_id === undefined ? '' : event.playback_id)
      }
      return
    }

    if (type === 'audio_end') {
      if (callbacks.onAudioEnd !== undefined) {
        callbacks.onAudioEnd()
      }
      return
    }

    if (type === 'asr_result') {
      const text: string = event.text === undefined ? '' : event.text.trim()
      if (event.final === true) {
        if (text.length === 0) {
          if (callbacks.onNotice !== undefined) {
            callbacks.onNotice('云端未返回有效识别文本')
          }
          return
        }
        callbacks.onFinal(text)
        return
      }
      if (text.length > 0) {
        callbacks.onInterim(text)
      }
      return
    }

    if (type === 'asr_ended' || type === 'cloud_closed') {
      const ended: string = type === 'asr_ended' ? '指令识别结束' : '云端会话结束'
      if (callbacks.onNotice !== undefined) {
        callbacks.onNotice(ended)
      }
      return
    }

    if (type === 'asr_error' || type === 'protocol_error') {
      const detail: string = event.error === undefined ? type : event.error
      const message: string = '语音服务异常：' + detail
      if (callbacks.onNotice !== undefined) {
        callbacks.onNotice(message)
      } else {
        callbacks.onError(message)
      }
      return
    }
  }

  private static failed(error: BusinessError): boolean {
    if (error === undefined || error === null) {
      return false
    }
    return error.code !== 0
  }
}
