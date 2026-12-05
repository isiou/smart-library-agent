/** DeepSeek TTS 流式播放：WS 文本事件 + 24kHz PCM 无缝调度 */
import { ttsWebSocketUrl } from '../api/speech'
import { getToken } from './session'
import { billingChars } from './audioRecord'

const SAMPLE_RATE = 24000
const MAX_BILLING_CHARS = 10000

/** 朗读前剥掉引用角标与代码块；其余 Markdown 由服务端 filter_markdown 处理 */
function spokenText(text) {
  return String(text)
    .replace(/```[\s\S]*?```/g, '（代码块已省略）')
    .replace(/\[\s*参考\s*\d+\s*\]/g, '')
    .trim()
}

/** 创建流式 TTS 播放器；speak 返回是否受理，stop 立即静音并断开 */
export function createTtsPlayer() {
  let ws = null
  let ctx = null
  let nextTime = 0
  let active = false
  let finished = false
  let endTimer = null
  let callbacks = {}

  /**
   * cleanup信息
   */
  function cleanup() {
    active = false
    finished = false
    if (endTimer) clearTimeout(endTimer)
    endTimer = null
    if (ws) {
      ws.onopen = null
      ws.onmessage = null
      ws.onerror = null
      ws.onclose = null
      try {
        ws.close()
      } catch {
        /** 已关闭 */
      }
    }
    ws = null
    if (ctx) ctx.close()
    ctx = null
    nextTime = 0
  }

  /**
   * playFrame信息
   *
   * @param buffer 参数值
   */
  function playFrame(buffer) {
    // 16 位 PCM 每样本 2 字节；空帧与奇数字节会让 Int16Array 构造抛错并卡住播放状态
    if (!(buffer instanceof ArrayBuffer) || !buffer.byteLength || buffer.byteLength % 2) return
    const pcm = new Int16Array(buffer)
    const floats = new Float32Array(pcm.length)
    for (let i = 0; i < pcm.length; i += 1) floats[i] = pcm[i] / 32768
    const audio = ctx.createBuffer(1, floats.length, SAMPLE_RATE)
    audio.copyToChannel(floats, 0)
    const source = ctx.createBufferSource()
    source.buffer = audio
    source.connect(ctx.destination)
    const startAt = Math.max(nextTime, ctx.currentTime)
    source.start(startAt)
    nextTime = startAt + audio.duration
  }

  /**
   * 处理消息信息
   *
   * @param event 参数值
   */
  function handleMessage(event) {
    if (event.data instanceof ArrayBuffer) {
      playFrame(event.data)
      return
    }
    let message = null
    try {
      message = JSON.parse(event.data)
    } catch {
      return
    }
    if (message.event === 'finish') {
      // 后端转发 finish 后立即断开连接，尾巴交给 endTimer 播完再关闭 AudioContext
      finished = true
      const wait = Math.max(0, (nextTime - ctx.currentTime) * 1000)
      endTimer = setTimeout(() => {
        cleanup()
        callbacks.onEnd?.()
      }, wait + 100)
    } else if (message.event === 'error') {
      if (finished) return
      cleanup()
      callbacks.onError?.(message.message || '语音合成失败')
    }
  }

  /**
   * speak信息
   *
   * @param text 参数值
   *
   * @returns 处理结果
   */
  function speak(text, { onEnd, onError } = {}) {
    const plain = spokenText(text)
    if (!plain || active) return false
    if (billingChars(plain) > MAX_BILLING_CHARS) {
      onError?.('朗读文本过长')
      return false
    }
    callbacks = { onEnd, onError }
    nextTime = 0
    finished = false
    active = true
    try {
      // 先建连接再建 AudioContext：任何一步失败都走同一个收尾，不留半初始化的哑状态
      ws = new WebSocket(ttsWebSocketUrl())
      ws.binaryType = 'arraybuffer'
      ctx = new AudioContext()
    } catch {
      cleanup()
      callbacks.onError?.('语音播放初始化失败')
      return false
    }
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: 'start', token: getToken() || undefined }))
      ws.send(JSON.stringify({ event: 'text', text: plain }))
      ws.send(JSON.stringify({ event: 'finish_text' }))
    }
    ws.onmessage = (event) => {
      try {
        handleMessage(event)
      } catch {
        // 解析或调度出错时必须收尾，否则 active 永久为真、朗读按钮再也不响应
        cleanup()
        callbacks.onError?.('语音播放失败')
      }
    }
    ws.onerror = () => {
      if (finished) return
      cleanup()
      callbacks.onError?.('语音合成连接失败')
    }
    ws.onclose = () => {
      // 收到 finish 后的关闭是正常收尾；此处 cleanup 会截断已调度未播完的音频
      if (finished) return
      // 未收到 finish 的关闭（坏令牌、首帧非 start、上游中断）零音频，报错而不是谎报播放成功
      if (active) {
        cleanup()
        callbacks.onError?.('朗读连接中断，请重试')
      }
    }
    return true
  }

  /** 停止信息 */
  function stop() {
    cleanup()
  }

  return {
    speak,
    stop,
    /** active信息 */
    get active() {
      return active
    },
  }
}
