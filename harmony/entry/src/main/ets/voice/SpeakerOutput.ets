// SpeakerOutput.ets —— 播放 relay 回传的 16 kHz / 单声道 / S16LE PCM。
//
// 「小星」的语音回复由电脑侧 SIS RTTS 合成后，经同一条 relay WebSocket 以二进制帧送回，
// 这里用 AudioRenderer 的 writeData 回调把它喂给扬声器。
// 本文件不持有云端凭据、不解析设备命令，也不依赖 Gateway。

import audio from '@ohos.multimedia.audio'

export const SPEAKER_SAMPLE_RATE: number = 16000

export class SpeakerOutput {
  private renderer: audio.AudioRenderer | null = null
  private chunk: Uint8Array = new Uint8Array(0)
  private offset: number = 0
  private queued: number = 0
  private closed: boolean = false

  // 开始一次播报：创建并启动渲染器，随后 push() 进来的 PCM 会被连续播放。
  async begin(): Promise<void> {
    await this.release()
    const options: audio.AudioRendererOptions = {
      streamInfo: {
        samplingRate: audio.AudioSamplingRate.SAMPLE_RATE_16000,
        channels: audio.AudioChannel.CHANNEL_1,
        sampleFormat: audio.AudioSampleFormat.SAMPLE_FORMAT_S16LE,
        encodingType: audio.AudioEncodingType.ENCODING_TYPE_RAW
      },
      rendererInfo: {
        content: audio.ContentType.CONTENT_TYPE_SPEECH,
        usage: audio.StreamUsage.STREAM_USAGE_VOICE_ASSISTANT,
        rendererFlags: 0
      }
    }
    const renderer: audio.AudioRenderer = await audio.createAudioRenderer(options)
    this.renderer = renderer
    this.closed = false
    this.chunk = new Uint8Array(0)
    this.offset = 0
    this.queued = 0
    renderer.on('writeData', (buffer: ArrayBuffer) => {
      const view: Uint8Array = new Uint8Array(buffer)
      const written: number = this.fill(view)
      if (written < view.length) {
        // 尾巴补零而不是返回 INVALID：避免渲染器在收尾时发生 underrun。
        view.fill(0, written)
      }
      return audio.AudioDataCallbackResult.VALID
    })
    await renderer.start()
  }

  push(pcm: ArrayBuffer): void {
    if (this.closed) {
      return
    }
    const incoming: Uint8Array = new Uint8Array(pcm)
    if (this.offset < this.chunk.length) {
      // 上一块还没播完，拼接保留剩余部分，保证字节顺序不被打乱。
      const remaining: Uint8Array = this.chunk.subarray(this.offset)
      const merged: Uint8Array = new Uint8Array(remaining.length + incoming.length)
      merged.set(remaining, 0)
      merged.set(incoming, remaining.length)
      this.chunk = merged
    } else {
      this.chunk = incoming
    }
    this.offset = 0
    this.queued += incoming.length
  }

  // 等待队列播完后释放渲染器；播放时长按 PCM 时长估算，另加一点收尾余量。
  async end(): Promise<void> {
    const total: number = this.queued
    if (this.renderer === null) {
      this.closed = true
      return
    }
    if (total > 0) {
      const seconds: number = total / (SPEAKER_SAMPLE_RATE * 2)
      const deadline: number = Date.now() + Math.ceil(seconds * 1000) + 400
      while (this.queued > 0 && Date.now() < deadline) {
        await SpeakerOutput.sleep(50)
      }
      await SpeakerOutput.sleep(200)
    }
    await this.release()
  }

  async release(): Promise<void> {
    this.closed = true
    const renderer: audio.AudioRenderer | null = this.renderer
    this.renderer = null
    if (renderer === null) {
      return
    }
    try {
      renderer.off('writeData')
    } catch (error) {
      // 已释放或未注册时忽略：释放流程必须继续。
    }
    try {
      await renderer.stop()
    } catch (error) {
      // 未处于运行态时忽略。
    }
    try {
      await renderer.release()
    } catch (error) {
      // 释放失败不阻塞上层状态机。
    }
  }

  isPlaying(): boolean {
    return this.renderer !== null
  }

  private fill(target: Uint8Array): number {
    let written: number = 0
    while (written < target.length) {
      if (this.offset >= this.chunk.length) {
        break
      }
      const available: number = this.chunk.length - this.offset
      const wanted: number = target.length - written
      const take: number = available < wanted ? available : wanted
      target.set(this.chunk.subarray(this.offset, this.offset + take), written)
      this.offset += take
      written += take
    }
    if (written > 0) {
      this.queued -= written
      if (this.queued < 0) {
        this.queued = 0
      }
    }
    return written
  }

  private static sleep(milliseconds: number): Promise<void> {
    return new Promise<void>((resolve: () => void) => {
      setTimeout(resolve, milliseconds)
    })
  }
}
