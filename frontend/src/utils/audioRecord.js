/** 麦克风采集：AudioContext 重采样 16kHz 单声道，编码 16 位 PCM WAV */

/** 按官方口径数计费字符：汉字算 2，其余算 1 */
export function billingChars(text) {
  let total = 0
  for (const ch of String(text)) {
    total += ch >= '\u4e00' && ch <= '\u9fff' ? 2 : 1
  }
  return total
}

/** 把 Float32 采样编码为 16 位 PCM WAV Blob
 * @param samples 参数值
 * @param sampleRate 参数值
 */
export function encodeWav(samples, sampleRate) {
  const buffer = new ArrayBuffer(44 + samples.length * 2)
  const view = new DataView(buffer)
  const writeString = (offset, text) => {
    for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i))
  }
  writeString(0, 'RIFF')
  view.setUint32(4, 36 + samples.length * 2, true)
  writeString(8, 'WAVE')
  writeString(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  writeString(36, 'data')
  view.setUint32(40, samples.length * 2, true)
  let offset = 44
  for (let i = 0; i < samples.length; i += 1) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    offset += 2
  }
  return new Blob([buffer], { type: 'audio/wav' })
}

/** 创建录音控制器；stop() 返回 Promise<Blob|null>，到时未停止则经 onMaxDuration 交出 Blob */
export function createRecorder({ maxSeconds = 120, onMaxDuration } = {}) {
  let ctx = null
  let stream = null
  let processor = null
  let source = null
  let gain = null
  let chunks = []
  let recording = false
  let timer = null

  /**
   * 启动信息
   */
  async function start() {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    try {
      ctx = new AudioContext({ sampleRate: 16000 })
      source = ctx.createMediaStreamSource(stream)
      processor = ctx.createScriptProcessor(4096, 1, 1)
      chunks = []
      processor.onaudioprocess = (event) => {
        chunks.push(new Float32Array(event.inputBuffer.getChannelData(0)))
      }
      source.connect(processor)
      // ScriptProcessor 要有下游连接才触发 audioprocess；gain=0 只让回调运行，不外放麦克风
      gain = ctx.createGain()
      gain.gain.value = 0
      processor.connect(gain)
      gain.connect(ctx.destination)
    } catch (error) {
      // 构造中途失败必须先停掉已拿到的麦克风，否则指示灯常亮且用户无法再次录音
      teardown()
      throw error
    }
    recording = true
    timer = setTimeout(() => {
      // 到时自动停止的录音必须交给调用方，否则用户随后点停止只能拿到 null
      if (!recording) return
      stop().then((blob) => {
        if (blob) onMaxDuration?.(blob)
      })
    }, maxSeconds * 1000)
  }

  /**
   * teardown信息
   */
  function teardown() {
    recording = false
    if (timer) clearTimeout(timer)
    timer = null
    if (processor) processor.disconnect()
    if (gain) gain.disconnect()
    if (source) source.disconnect()
    if (stream) stream.getTracks().forEach((track) => track.stop())
    if (ctx) ctx.close()
    processor = null
    gain = null
    source = null
    stream = null
    ctx = null
  }

  /** 停止采集并编码 WAV；未在录音或没有采样时返回 null */
  async function stop() {
    if (!recording) return null
    const rate = ctx.sampleRate
    const total = chunks.reduce((sum, chunk) => sum + chunk.length, 0)
    // 零采样编码只有 WAV 头，上游转写必然失败；交给调用方按未录到处理
    if (!total) {
      teardown()
      return null
    }
    const samples = new Float32Array(total)
    let offset = 0
    for (const chunk of chunks) {
      samples.set(chunk, offset)
      offset += chunk.length
    }
    teardown()
    return encodeWav(samples, rate)
  }

  /** 取消信息 */
  function cancel() {
    teardown()
    chunks = []
  }

  return {
    start,
    stop,
    cancel,
    /** recording信息 */
    get recording() {
      return recording
    },
  }
}
