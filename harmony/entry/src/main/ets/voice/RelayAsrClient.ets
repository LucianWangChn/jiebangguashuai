// RelayAsrClient.ets —— 平板到现场电脑 voice.relay 的受鉴权 WebSocket 客户端。
//
// 协议（与 voice/wake.py、voice/relay.py 一致）：
//   连接：携带 Authorization: Bearer <局域网令牌>（令牌只来自部署注入，不写日志）
//   上行：{"type":"start"} → 二进制 16 kHz PCM 帧 → {"type":"end"} → {"type":"speak","text":...}
//   下行：wake_listening{keyword,mode} / wake{keyword} /
//         cloud_connected / asr_started / asr_result{text,final} / asr_ended /
//         cloud_closed / asr_error / protocol_error /
//         audio_begin{...} → 二进制 PCM → audio_end
//
// 唤醒词由电脑侧的小模型判定：平板从 {"type":"start"} 起连续上传 PCM，
// 只有在收到 wake 之后云端才开始识别。本文件不持有华为云 AK/SK，
// 也不解析设备命令；它只把文本和音频交给上层。

import webSocket from '@ohos.net.webSocket'
import { BusinessError } from '@kit.BasicServicesKit'
import { VoiceDeploymentConfig } from './VoiceDeployment'

interface RelayAsrEvent {
  type: string
  text?: string
  final?: boolean
  error?: string
  event?: string
  keyword?: string
  mode?: string
  sample_rate?: number
  channels?: number
  format?: string
  bytes?: number
}

export interface RelayAsrCallbacks {
  onListening?: (keyword: string, mode: string) => void
  onWake?: (keyword: string) => void
  onInterim: (text: string) => void
  onFinal: (text: string) => void
  onAudioBegin?: () => void
  onAudio?: (pcm: ArrayBuffer) => void
  onAudioEnd?: () => void
  // 云端（ASR）级别的问题：relay 会自己回到等待唤醒词阶段，因此这不是致命错误。
  onNotice?: (detail: string) => void
  onError: (detail: string) => void
}

// ArkTS 要求对象字面量对应显式声明的接口，不能直接 stringify 匿名字面量。
interface RelaySpeakCommand {
  type: string
  text: string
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
          // 二进制帧只可能是 relay 回传的合成语音，不参与文本识别。
          if (callbacks.onAudio !== undefined) {
            callbacks.onAudio(value)
          }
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
    this.sendText('{"type":"end"}')
  }

  // 请求电脑侧用 SIS RTTS 合成一句话并回传 PCM；回传内容经 onAudio 到达。
  speak(text: string): void {
    const command: RelaySpeakCommand = { type: 'speak', text: text }
    this.sendText(JSON.stringify(command))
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

  private sendText(payload: string): void {
    const socket: webSocket.WebSocket | null = this.socket
    if (socket === null || !this.connected || this.terminal) {
      return
    }
    socket.send(payload, (error: BusinessError) => {
      // 与 sendPcm 一致：错误由连接级回调收敛。
    })
  }

  private handleMessage(raw: string, callbacks: RelayAsrCallbacks): void {
    let event: RelayAsrEvent
    try {
      event = JSON.parse(raw) as RelayAsrEvent
    } catch (error) {
      return
    }
    const type: string = event.type === undefined ? '' : event.type

    if (type === 'wake_listening') {
      // 电脑侧小模型开始听唤醒词；mode 说明它是否真的在等唤醒词。
      if (callbacks.onListening !== undefined) {
        const keyword: string = event.keyword === undefined ? '' : event.keyword
        const mode: string = event.mode === undefined ? '' : event.mode
        callbacks.onListening(keyword, mode)
      }
      return
    }

    if (type === 'wake') {
      if (callbacks.onWake !== undefined) {
        callbacks.onWake(event.keyword === undefined ? '' : event.keyword)
      }
      return
    }

    if (type === 'audio_begin') {
      if (callbacks.onAudioBegin !== undefined) {
        callbacks.onAudioBegin()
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
          this.fail(callbacks, '云端未返回有效识别文本')
          return
        }
        // 注意：这里绝不能置 terminal。多轮对话下一条指令结束后麦克风仍要持续上传
        // （否则「小星」再也唤不醒），随后的 speak 请求也必须发得出去。
        // terminal 只保留给真正的传输故障。
        callbacks.onFinal(text)
        return
      }
      if (text.length > 0) {
        callbacks.onInterim(text)
      }
      return
    }

    if (type === 'asr_ended' || type === 'cloud_closed') {
      // 云端会话结束/掉线不是传输故障：relay 会退回等待唤醒词阶段并重新广播 wake_listening。
      const ended: string = type === 'asr_ended' ? '识别结束但未返回最终文本' : '云端会话提前结束'
      if (callbacks.onNotice !== undefined) {
        callbacks.onNotice(ended)
        return
      }
      this.fail(callbacks, ended)
      return
    }

    if (type === 'asr_error' || type === 'protocol_error') {
      const detail: string = event.error === undefined ? type : event.error
      const message: string = '语音服务错误：' + detail
      if (type === 'asr_error' && callbacks.onNotice !== undefined) {
        callbacks.onNotice(message)
        return
      }
      this.fail(callbacks, message)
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
