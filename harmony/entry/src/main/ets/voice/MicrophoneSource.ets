// MicrophoneSource.ets —— 16 kHz / 16-bit / 单声道 PCM 采集。
//
// 采集只在 VoiceController 收到（本地）唤醒之后启动，停止时立即释放 AudioCapturer。
// 本文件不包含云端凭据、relay 地址、设备命令或 Gateway 依赖；帧只交给上层识别器。

import audio from '@ohos.multimedia.audio'

export const VOICE_SAMPLE_RATE: number = 16000
export const VOICE_CHANNEL_COUNT: number = 1
export const VOICE_BYTES_PER_SAMPLE: number = 2
export const VOICE_FRAME_MILLISECONDS: number = 40
// 40 ms @ 16 kHz / 单声道 / 16-bit = 1280 字节，与桌面 voice/ 链路的 ASR 上传帧一致。
export const VOICE_FRAME_BYTES: number =
  VOICE_SAMPLE_RATE * VOICE_FRAME_MILLISECONDS / 1000 * VOICE_BYTES_PER_SAMPLE * VOICE_CHANNEL_COUNT

export class MicrophoneSource {
  private capturer: audio.AudioCapturer | null = null
  private running: boolean = false

  async start(onFrame: (frame: ArrayBuffer) => void, onError: (detail: string) => void): Promise<void> {
    if (this.running) {
      return
    }
    const options: audio.AudioCapturerOptions = {
      streamInfo: {
        samplingRate: audio.AudioSamplingRate.SAMPLE_RATE_16000,
        channels: audio.AudioChannel.CHANNEL_1,
        sampleFormat: audio.AudioSampleFormat.SAMPLE_FORMAT_S16LE,
        encodingType: audio.AudioEncodingType.ENCODING_TYPE_RAW
      },
      capturerInfo: {
        source: audio.SourceType.SOURCE_TYPE_MIC,
        capturerFlags: 0
      }
    }
    try {
      const capturer: audio.AudioCapturer = await audio.createAudioCapturer(options)
      this.capturer = capturer
      capturer.on('readData', (buffer: ArrayBuffer) => {
        if (!this.running) {
          return
        }
        onFrame(buffer)
      })
      await capturer.start()
      this.running = true
    } catch (error) {
      this.running = false
      this.capturer = null
      onError('麦克风采集不可用：' + (error as Error).message)
    }
  }

  async stop(): Promise<void> {
    this.running = false
    const capturer: audio.AudioCapturer | null = this.capturer
    this.capturer = null
    if (capturer === null) {
      return
    }
    try {
      capturer.off('readData')
    } catch (error) {
      // 已释放或无监听者时忽略：停止流程必须继续。
    }
    try {
      await capturer.stop()
    } catch (error) {
      // 未处于运行态时忽略。
    }
    try {
      await capturer.release()
    } catch (error) {
      // 释放失败不阻塞上层状态机回到 IDLE。
    }
  }

  isRunning(): boolean {
    return this.running
  }
}
