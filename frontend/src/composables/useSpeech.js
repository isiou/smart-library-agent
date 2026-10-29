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

/** 语音输入与播报：能力检测 + 识别回调 + 卸载时释放，全部在客户端完成。 */
export function useSpeech() {
  const asrSupported = computed(() => !!getSpeechRecognition())
  const ttsSupported = computed(() => typeof window !== 'undefined' && 'speechSynthesis' in window)

  const listening = ref(false)
  const speaking = ref(false)
  const error = ref('')

  let recognition = null
  // Chrome 下 `SpeechSynthesisUtterance` 若没有外部引用，可能在播报结束前被回收，
  // `onend` 不再触发，`speaking` 会永远停在 true。
  let currentUtterance = null

  /**
   * 开始听写，最终转写文本交给 `onResult`。
   * 不支持时返回 false，调用方据此隐藏或禁用入口。
   */
  function startListening(onResult, lang = 'zh-CN') {
    const Recognition = getSpeechRecognition()
    if (!Recognition) {
      error.value = '当前浏览器不支持语音输入'
      return false
    }
    error.value = ''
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
    recognition.interimResults = false

    recognition.onresult = (event) => {
      const transcript = Array.from(event.results)
        .map((r) => r[0]?.transcript || '')
        .join('')
        .trim()
      if (transcript) onResult(transcript)
    }
    recognition.onerror = (event) => {
      // "no-speech" 与 "aborted" 是用户的正常操作结果，不是故障。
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
