// SpeakerOutput.ets —— 播放 relay 回传的 16 kHz / 单声道 / S16LE PCM。
//
// 「小星」的语音回复由电脑侧 SIS RTTS 合成后，经同一条 relay WebSocket 以二进制帧送回，
// 这里用 AudioRenderer 的 writeData 回调把它喂给扬声器。
//
// 一个容易踩的坑：audio_begin 之后 PCM 帧是毫秒级到达的，而 createAudioRenderer 要几十到
// 几百毫秒。因此 begin() 必须**先**开始收帧再创建渲染器，否则整段语音会在渲染器就绪前被丢掉，
// 表现为"有反应但没声音"。
//
// 本文件不持有云端凭据、不解析设备命令，也不依赖 Gateway。

import audio from '@ohos.multimedia.audio'

export const SPEAKER_SAMPLE_RATE: number = 16000
const MAX_QUEUED_BYTES: number = SPEAKER_SAMPLE_RATE * 2 * 30 // 30 秒上限，防御性

export class SpeakerOutput {
  private renderer: audio.AudioRenderer | null = null
  private chunk: Uint8Array = new Uint8Array(0)
  private offset: number = 0
  private queued: number = 0
  private accepting: boolean = false
  private finishing: boolean = false
  private received: number = 0
  private filled: number = 0
  private reporter: (detail: string) => void = (detail: string) => {}
  // audio_begin 与 audio_end 几乎同时到达，而创建渲染器是异步的。end() 必须先等
  // begin() 完成，否则会在渲染器就绪前 teardown，把整段音频清成静音。
  private beginSignal: Promise<void> = Promise.resolve()
  private beginResolve: (() => void) | null = null
  private prepared: boolean = false

  // 字节级进度上报：出问题时能直接分清"没收到"还是"收到但没播"。
  setReporter(reporter: (detail: string) => void): void {
    this.reporter = reporter
  }

  // 在向 relay 确认接收前同步进入收帧状态。网络帧即使早于麦克风释放和
  // AudioRenderer 创建到达，也会进入缓冲区，不会被静默丢弃。
  prepare(): void {
    this.beginSignal = new Promise<void>((resolve: () => void) => {
      this.beginResolve = resolve
    })
    this.chunk = new Uint8Array(0)
    this.offset = 0
    this.queued = 0
    this.accepting = true
    this.finishing = false
    this.received = 0
    this.filled = 0
    this.prepared = true
  }

  // 开始一次播报。prepare() 已先进入收帧状态，再异步创建渲染器；这中间的帧会进缓冲区而不是被丢弃。
  async begin(): Promise<void> {
    if (!this.prepared) {
      this.prepare()
    }
    try {
      await this.beginInner()
    } finally {
      const resolve: (() => void) | null = this.beginResolve
      this.beginResolve = null
      if (resolve !== null) {
        resolve()
      }
    }
  }

  private async beginInner(): Promise<void> {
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
    if (!this.accepting || this.finishing) {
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
    this.received += incoming.length
    if (this.queued > MAX_QUEUED_BYTES) {
      // 只可能在 relay 行为异常时触发：丢弃最旧的整块，避免无限增长。
      this.chunk = new Uint8Array(0)
      this.offset = 0
      this.queued = 0
    }
  }

  // 等待队列播完后释放渲染器；播放时长按 PCM 时长估算，另加一点收尾余量。
  async end(): Promise<void> {
    // Wait for the renderer to exist before judging the queue, otherwise a fast
    // audio_end would tear down a begin() that is still creating the renderer.
    try {
      await this.beginSignal
    } catch (error) {
      // begin() 失败已经由调用方记录；这里只负责继续收尾。
    }
    this.finishing = true
    const total: number = this.queued
    if (this.renderer !== null && total > 0) {
      const seconds: number = total / (SPEAKER_SAMPLE_RATE * 2)
      const deadline: number = Date.now() + Math.ceil(seconds * 1000) + 600
      while (this.queued > 0 && Date.now() < deadline) {
        await SpeakerOutput.sleep(50)
      }
      await SpeakerOutput.sleep(250)
    }
    this.reporter('播报结束：收到 ' + this.received.toString() + ' 字节，实际送入渲染器 '
      + this.filled.toString() + ' 字节')
    await this.teardown()
  }

  async release(): Promise<void> {
    await this.teardown()
  }

  isPlaying(): boolean {
    return this.renderer !== null
  }

  private async teardown(): Promise<void> {
    this.accepting = false
    this.prepared = false
    const renderer: audio.AudioRenderer | null = this.renderer
    this.renderer = null
    this.chunk = new Uint8Array(0)
    this.offset = 0
    this.queued = 0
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
      this.filled += written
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
