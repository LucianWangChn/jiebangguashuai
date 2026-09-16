// NativeKwsWakeWordDetector.ets —— 平板端原生离线唤醒词检测器（sherpa-onnx KWS）
//
// 架构职责：
//   麦克风 16 kHz S16LE PCM 直接喂入本模块；
//   在平板本地 arm64 CPU 上运行 sherpa-onnx Zipformer 3M int8 KWS 模型；
//   未命中唤醒词时，音频仅在内存中处理丢弃，绝不建立网络连接、绝不上传 PCM；
//   仅在检测到关键词「小星小星」/「小星」时，触发 onWake 回调。

import fs from '@ohos.file.fs'
import { common } from '@kit.AbilityKit'
import { KeywordSpotter, KeywordSpotterConfig, OnlineStream } from 'sherpa_onnx'
import { WakeWordDetector } from './VoiceController'

export class NativeKwsWakeWordDetector implements WakeWordDetector {
  private readonly context: common.Context
  private spotter: KeywordSpotter | null = null
  private stream: OnlineStream | null = null
  private onWakeCallback: (() => void) | null = null
  private onErrorCallback: ((detail: string) => void) | null = null
  private armed: boolean = false
  private initializing: boolean = false
  private initialized: boolean = false

  constructor(context: common.Context) {
    this.context = context
  }

  /**
   * 初始化 KWS 引擎：将 rawfile 模型解压到应用沙箱，并创建 KeywordSpotter 实例
   */
  public async ensureInitialized(): Promise<void> {
    if (this.initialized) {
      return
    }
    if (this.initializing) {
      while (this.initializing) {
        await new Promise<void>((resolve) => setTimeout(resolve, 50))
      }
      return
    }
    this.initializing = true
    try {
      const kwsDir: string = await this.prepareModelFiles()

      const config: KeywordSpotterConfig = new KeywordSpotterConfig()
      config.featConfig.sampleRate = 16000
      config.featConfig.featureDim = 80
      config.modelConfig.transducer.encoder = `${kwsDir}/encoder.int8.onnx`
      config.modelConfig.transducer.decoder = `${kwsDir}/decoder.onnx`
      config.modelConfig.transducer.joiner = `${kwsDir}/joiner.int8.onnx`
      config.modelConfig.tokens = `${kwsDir}/tokens.txt`
      config.modelConfig.numThreads = 2
      config.modelConfig.provider = 'cpu'
      config.keywordsFile = `${kwsDir}/keywords.txt`
      config.keywordsScore = 1.5
      config.keywordsThreshold = 0.25

      this.spotter = new KeywordSpotter(config)
      this.stream = this.spotter.createStream()
      this.initialized = true
    } catch (error) {
      const errObj: Error = error instanceof Error ? error : new Error(String(error))
      const msg: string = `KWS 初始化失败: ${errObj.message}`
      if (this.onErrorCallback !== null) {
        this.onErrorCallback(msg)
      }
      throw errObj
    } finally {
      this.initializing = false
    }
  }

  /**
   * 启动唤醒词监听
   */
  start(onWake: () => void, onError: (detail: string) => void): void {
    this.onWakeCallback = onWake
    this.onErrorCallback = onError
    this.armed = true
    if (this.spotter !== null && this.stream !== null) {
      try {
        this.spotter.reset(this.stream)
      } catch (err) {
        // ignore
      }
    } else {
      this.ensureInitialized().catch((err: Error) => {
        onError(`端侧唤醒引擎启动异常: ${err.message}`)
      })
    }
  }

  /**
   * 停止唤醒词监听
   */
  stop(): void {
    this.armed = false
    this.onWakeCallback = null
    this.onErrorCallback = null
    if (this.spotter !== null && this.stream !== null) {
      try {
        this.spotter.reset(this.stream)
      } catch (err) {
        // ignore
      }
    }
  }

  /**
   * 接收麦克风 16 kHz S16LE PCM 音频帧并执行端侧本地检测
   */
  feedPcm(frame: ArrayBuffer): void {
    if (!this.armed || this.spotter === null || this.stream === null) {
      return
    }
    try {
      const int16 = new Int16Array(frame)
      if (int16.length === 0) {
        return
      }
      const float32 = new Float32Array(int16.length)
      for (let i = 0; i < int16.length; i++) {
        float32[i] = int16[i] / 32768.0
      }

      this.stream.acceptWaveform({ samples: float32, sampleRate: 16000 })

      while (this.spotter.isReady(this.stream)) {
        this.spotter.decode(this.stream)
      }

      const result = this.spotter.getResult(this.stream)
      if (result && result.keyword && result.keyword.trim().length > 0) {
        this.spotter.reset(this.stream)
        if (this.onWakeCallback !== null) {
          this.onWakeCallback()
        }
      }
    } catch (err) {
      // feedPcm silent fail-safe
    }
  }

  /**
   * 将模型文件从应用 rawfile 提取至应用私有沙箱 files/kws/
   */
  private async prepareModelFiles(): Promise<string> {
    const filesDir: string = this.context.filesDir
    const kwsDir: string = `${filesDir}/kws`

    if (!fs.accessSync(kwsDir)) {
      fs.mkdirSync(kwsDir)
    }

    const files: string[] = [
      'encoder.int8.onnx',
      'decoder.onnx',
      'joiner.int8.onnx',
      'tokens.txt',
      'keywords.txt'
    ]

    for (const file of files) {
      const destPath: string = `${kwsDir}/${file}`
      if (!fs.accessSync(destPath)) {
        const content: Uint8Array = await this.context.resourceManager.getRawFileContent(`kws/${file}`)
        const fileHandle = fs.openSync(destPath, fs.OpenMode.CREATE | fs.OpenMode.READ_WRITE)
        fs.writeSync(fileHandle.fd, content.buffer)
        fs.closeSync(fileHandle.fd)
      }
    }

    return kwsDir
  }
}
