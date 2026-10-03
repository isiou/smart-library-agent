/**
 * 多模态交互：语音输入与语音播报（Tier 1.4）
 *
 * 赛题方向「（二）2 智能参考咨询与智慧馆员」要求多模态交互方式（语音、文字、表情）。
 *
 * 实现选择：使用浏览器原生的 Web Speech API，而不是云端 TTS/ASR。
 * 理由：
 *   1. 零成本、零密钥、零后端改动 —— 不需要新增依赖或付费服务；
 *   2. 语音数据不出本机，图书馆场景下隐私更可控；
 *   3. 演示时不需要网络即可工作。
 * 代价：语音质量取决于浏览器/系统，且 Safari/Firefox 支持不完整，因此所有入口
 * 都要按能力检测结果隐藏，而不是报错。
 */
import { computed, onBeforeUnmount, ref } from 'vue'

function getSpeechRecognition() {
  if (typeof window === 'undefined') return null
  return window.SpeechRecognition || window.webkitSpeechRecognition || null
}

export function useSpeech() {
  const asrSupported = computed(() => !!getSpeechRecognition())
  const ttsSupported = computed(() => typeof window !== 'undefined' && 'speechSynthesis' in window)

  const listening = ref(false)
  const speaking = ref(false)
  const error = ref('')

  let recognition = null

  /**
   * Start dictation. `onResult` receives the final transcript.
   * Returns false when unsupported, so callers can hide/disable the button.
   */
  function startListening(onResult, lang = 'zh-CN') {
    const Recognition = getSpeechRecognition()
    if (!Recognition) {
      error.value = '当前浏览器不支持语音输入'
      return false
    }
    error.value = ''
    stopSpeaking()

    try {
      recognition = new Recognition()
    } catch (e) {
      error.value = `语音识别初始化失败：${e.message}`
      return false
    }

    recognition.lang = lang
    recognition.continuous = false
    recognition.interimResults = false

    recognition.onresult = (event) => {
      const transcript = Array.from(event.results)
        .map((r) => r[0]?.transcript || '')
        .join('')
        .trim()
      if (transcript) onResult(transcript)
    }
    recognition.onerror = (event) => {
      // "no-speech" and "aborted" are normal user outcomes, not failures.
      if (!['no-speech', 'aborted'].includes(event.error)) {
        error.value = `语音识别失败：${event.error}`
      }
      listening.value = false
    }
    recognition.onend = () => {
      listening.value = false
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
    if (recognition) {
      try {
        recognition.stop()
      } catch {
        /* already stopped */
      }
    }
    listening.value = false
  }

  /** Speak `text`. Strips markdown so symbols are not read aloud. */
  function speak(text, lang = 'zh-CN') {
    if (!ttsSupported.value || !text) return false
    stopSpeaking()

    // Markdown noise would otherwise be pronounced ("星号星号").
    const plain = String(text)
      .replace(/```[\s\S]*?```/g, '（代码块已省略）')
      .replace(/`([^`]*)`/g, '$1')
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
      .replace(/^[#>\-*+\s]+/gm, '')
      .replace(/[*_~]/g, '')
      .replace(/\s+/g, ' ')
      .trim()

    if (!plain) return false

    const utterance = new SpeechSynthesisUtterance(plain.slice(0, 2000))
    utterance.lang = lang
    utterance.rate = 1.0
    utterance.onend = () => {
      speaking.value = false
    }
    utterance.onerror = () => {
      speaking.value = false
    }
    window.speechSynthesis.speak(utterance)
    speaking.value = true
    return true
  }

  function stopSpeaking() {
    if (ttsSupported.value) {
      try {
        window.speechSynthesis.cancel()
      } catch {
        /* ignore */
      }
    }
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
