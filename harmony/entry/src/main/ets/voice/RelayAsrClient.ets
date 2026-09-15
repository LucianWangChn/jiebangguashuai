// RelayAsrClient.ets —— 平板到电脑 voice.relay 的受鉴权 WebSocket 客户端。
//
// 协议（与 voice/relay.py、voice/sis.py 一致）：
//   连接：携带 Authorization: Bearer <局域网令牌>（令牌只来自部署注入，不写日志）
//   上行：{"type":"start"} → 二进制 16 kHz PCM 帧 → {"type":"end"}
//   下行：cloud_connected / asr_started / asr_result{text,final} / asr_ended /
//         cloud_closed / asr_error / protocol_error
//
// 本文件不持有华为云 AK/SK，也不解析设备命令；它只把文本交给上层状态机。

import webSocket from '@ohos.net.webSocket'
import { BusinessError } from '@kit.BasicServicesKit'
import { VoiceDeploymentConfig } from './VoiceDeployment'

interface RelayAsrEvent {
  type: string
  text?: string
  final?: boolean
  error?: string
  event?: string
}

export interface RelayAsrCallbacks {
  onInterim: (text: string) => void
  onFinal: (text: string) => void
  onError: (detail: string) => void
}

export class RelayAsrClient {
  private socket: webSocket.WebSocket | null = null
  private connected: boolean = false
  private terminal: boolean = false

  connect(config: VoiceDeploymentConfig, callbacks: RelayAsrCallbacks): Promise<void> {
    return new Promise<void>((resolve: () => void, reject: (error: Error) => void) => {
      const socket: webSocket.WebSocket = webSocket.createWebSocket()
      this.socket = socket
      this.connected = false
      this.terminal = false

      const options: webSocket.WebSocketRequestOptions = {
        header: { Authorization: 'Bearer ' + config.relayToken }
      }

      socket.on('open', () => {
        this.connected = true
        socket.send('{"type":"start"}', (error: BusinessError) => {
          if (RelayAsrClient.failed(error)) {
            this.fail(callbacks, '语音会话启动失败')
            return
          }
          resolve()
        })
      })

      socket.on('message', (error: BusinessError, value: string | ArrayBuffer) => {
        if (typeof value !== 'string') {
          // relay 只回送 JSON 文本事件；二进制帧不参与文本识别。
          return
        }
        this.handleMessage(value, callbacks)
      })

      socket.on('close', () => {
        this.connected = false
        this.fail(callbacks, '语音连接已关闭，未获得最终文本')
      })

      socket.on('error', (error: BusinessError) => {
        this.fail(callbacks, '语音连接错误')
      })

      socket.connect(config.relayUrl, options, (error: BusinessError) => {
        if (RelayAsrClient.failed(error)) {
          this.terminal = true
          reject(new Error('无法连接语音 relay'))
        }
      })
    })
  }

  sendPcm(frame: ArrayBuffer): void {
    const socket: webSocket.WebSocket | null = this.socket
    if (socket === null || !this.connected || this.terminal) {
      return
    }
    socket.send(frame, (error: BusinessError) => {
      // 传输异常统一由 on('error') / on('close') 收敛为一次终态失败。
    })
  }

  finish(): void {
    const socket: webSocket.WebSocket | null = this.socket
    if (socket === null || !this.connected || this.terminal) {
      return
    }
    socket.send('{"type":"end"}', (error: BusinessError) => {
      // 结束帧失败不影响本地资源释放。
    })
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
    } catch (error) {
      // 已关闭的连接重复解绑时忽略。
    }
    try {
      await socket.close()
    } catch (error) {
      // 关闭失败不阻塞状态机复位。
    }
  }

  private handleMessage(raw: string, callbacks: RelayAsrCallbacks): void {
    let event: RelayAsrEvent
    try {
      event = JSON.parse(raw) as RelayAsrEvent
    } catch (error) {
      return
    }
    const type: string = event.type === undefined ? '' : event.type

    if (type === 'asr_result') {
      const text: string = event.text === undefined ? '' : event.text.trim()
      if (event.final === true) {
        if (text.length === 0) {
          this.fail(callbacks, '云端未返回有效识别文本')
          return
        }
        this.terminal = true
        callbacks.onFinal(text)
        return
      }
      if (text.length > 0) {
        callbacks.onInterim(text)
      }
      return
    }

    if (type === 'asr_ended' || type === 'cloud_closed') {
      this.fail(callbacks, type === 'asr_ended' ? '识别结束但未返回最终文本' : '云端会话提前结束')
      return
    }

    if (type === 'asr_error' || type === 'protocol_error') {
      const detail: string = event.error === undefined ? type : event.error
      this.fail(callbacks, '语音服务错误：' + detail)
      return
    }

    // cloud_connected / asr_started / asr_event 只表示会话推进，不产生可派发文本。
  }

  private fail(callbacks: RelayAsrCallbacks, detail: string): void {
    if (this.terminal) {
      return
    }
    this.terminal = true
    this.connected = false
    callbacks.onError(detail)
  }

  private static failed(error: BusinessError): boolean {
    if (error === undefined || error === null) {
      return false
    }
    return error.code !== 0
  }
}
