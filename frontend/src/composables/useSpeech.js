/**
 * 多模态交互：语音输入与语音播报（Tier 1.4）
 *
 * 赛题方向「（二）2 智能参考咨询与智慧馆员」要求多模态交互方式（语音、文字、表情）。
 *
 * 实现选择：使用浏览器原生的 Web Speech API，而不是云端 TTS/ASR。
 * 理由：
 *   1) 零成本、零密钥、零后端改动 —— 不需要新增依赖或付费服务；
 *   2) 语音数据不出本机，图书馆场景下隐私更可控；
 *   3) 演示时不需要网络即可工作。
 * 代价：语音质量取决于浏览器/系统，且 Safari/Firefox 支持不完整，因此所有入口
 * 都要按能力检测结果隐藏，而不是报错。
 */
import { computed, onBeforeUnmount, ref } from 'vue'

/** 取浏览器实现的语音识别构造器；不支持时返回 null（入口据此隐藏）。 */
function getSpeechRecognition() {
  if (typeof window === 'undefined') return null
  return window.SpeechRecognition || window.webkitSpeechRecognition || null
}

/**
 * Web Speech API 只在安全上下文可用：HTTPS 或 localhost / 127.0.0.1。
 * 局域网 HTTP 下 Chrome 可能暴露构造器，但 start() 会被拒绝；
 * 与其留一个点了没反应的麦克风，不如由能力检测隐藏入口。
 */
function isSecureSpeechContext() {
  if (typeof window === 'undefined') return false
  if (window.isSecureContext) return true
  const host = window.location?.hostname || ''
  return ['localhost', '127.0.0.1', '[::1]', '::1'].includes(host)
}

const ASR_ERROR_MESSAGES = {
  'not-allowed': '麦克风权限被拒绝，请在浏览器地址栏允许麦克风后重试',
  'service-not-allowed': '浏览器语音服务不可用，请使用 HTTPS 或 localhost，并检查网络',
  'audio-capture': '没有检测到麦克风，请检查设备',
  network: '语音识别服务连接失败，请检查网络后重试',
}

/** 语音输入与播报：能力检测 + 识别回调 + 卸载时释放，全部在客户端完成。 */
export function useSpeech() {
  const asrSupported = computed(() => isSecureSpeechContext() && !!getSpeechRecognition())
  const ttsSupported = computed(() => typeof window !== 'undefined' && 'speechSynthesis' in window)

  const listening = ref(false)
  const speaking = ref(false)
  const error = ref('')

  let recognition = null
  let gotResult = false
  let stoppedByUser = false
  // Chrome 下 `SpeechSynthesisUtterance` 若没有外部引用，可能在播报结束前被回收，
  // `onend` 不再触发，`speaking` 会永远停在 true。
  let currentUtterance = null

  /**
   * 开始听写，转写文本交给 `onResult`。`interimResults` 打开：
   * 识别过程中就回调，调用方可以实时回填输入框，而不是等到整段结束才有反应。
   * 不支持时返回 false，调用方据此隐藏或禁用入口。
   */
  function startListening(onResult, lang = 'zh-CN') {
    const Recognition = getSpeechRecognition()
    if (!Recognition) {
      error.value = '当前浏览器不支持语音输入'
      return false
    }
    error.value = ''
    gotResult = false
    stoppedByUser = false
    stopSpeaking()
    // 上一次识别若还在跑，先摘掉回调再中止；否则它的 `onend` 会把新一次识别的
    // `listening` 置回 false。
    if (recognition) {
      recognition.onresult = null
      recognition.onerror = null
      recognition.onend = null
      try {
        recognition.abort()
      } catch {
        /* 已经结束 */
      }
    }

    try {
      recognition = new Recognition()
    } catch (e) {
      error.value = `语音识别初始化失败：${e.message}`
      return false
    }

    recognition.lang = lang
    recognition.continuous = false
    recognition.interimResults = true
    recognition.maxAlternatives = 1

    recognition.onresult = (event) => {
      let transcript = ''
      let isFinal = false
      // `SpeechRecognitionResultList` 是类数组而不是数组：部分浏览器不实现
      // `Symbol.iterator`，用 `for...of` 会直接抛错，必须按下标遍历。
      for (let i = 0; i < event.results.length; i += 1) {
        const result = event.results[i]
        const alternative = result?.[0]
        if (!alternative) continue
        transcript += alternative.transcript || ''
        if (result.isFinal) isFinal = true
      }
      transcript = transcript.trim()
      if (!transcript) return
      gotResult = true
      onResult(transcript, isFinal)
    }
    recognition.onerror = (event) => {
      // "no-speech" 与 "aborted" 是用户的正常操作结果，不是故障。
      if (!['no-speech', 'aborted'].includes(event.error)) {
        error.value = ASR_ERROR_MESSAGES[event.error] || `语音识别失败：${event.error}`
      }
      listening.value = false
    }
    recognition.onend = () => {
      listening.value = false
      if (!gotResult && !error.value && !stoppedByUser) {
        error.value = '没有识别到语音，请靠近麦克风再试一次'
      }
    }

    try {
      recognition.start()
      listening.value = true
      return true
    } catch (e) {
      error.value = `无法开始录音：${e.message}`
      listening.value = false
      return false
    }
  }

  function stopListening() {
    stoppedByUser = true
    if (recognition) {
      try {
        recognition.stop()
      } catch {
        /* 已经停了 */
      }
    }
    listening.value = false
  }

  /** 朗读 `text`：先剥掉 markdown，否则符号会被逐个念出来。 */
  function speak(text, lang = 'zh-CN') {
    if (!ttsSupported.value || !text) return false
    stopSpeaking()

    const plain = String(text)
      .replace(/```[\s\S]*?```/g, '（代码块已省略）')
      .replace(/`([^`]*)`/g, '$1')
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
      // 引用角标是界面导航信息，读屏时逐条念“参考 1”只会打断正文。
      .replace(/\[\s*参考\s*\d+\s*\]/g, '')
      .replace(/^[#>\-*+\s]+/gm, '')
      .replace(/[*_~]/g, '')
      .replace(/\s+/g, ' ')
      .trim()

    if (!plain) return false

    const spoken = plain.length > 2000 ? `${plain.slice(0, 2000)}。后文较长，已省略。` : plain
    const utterance = new SpeechSynthesisUtterance(spoken)
    utterance.lang = lang
    utterance.rate = 1.0
    utterance.onend = () => {
      currentUtterance = null
      speaking.value = false
    }
    utterance.onerror = () => {
      currentUtterance = null
      speaking.value = false
    }
    currentUtterance = utterance
    window.speechSynthesis.speak(utterance)
    speaking.value = true
    return true
  }

  function stopSpeaking() {
    if (ttsSupported.value) {
      try {
        window.speechSynthesis.cancel()
      } catch {
        /* 忽略 */
      }
    }
    currentUtterance = null
    speaking.value = false
  }

  onBeforeUnmount(() => {
    stopListening()
    stopSpeaking()
  })

  return {
    asrSupported,
    ttsSupported,
    listening,
    speaking,
    error,
    startListening,
    stopListening,
    speak,
    stopSpeaking,
  }
}
