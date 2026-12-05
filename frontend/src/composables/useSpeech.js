/** 多模态交互：语音输入与语音播报（Tier 1.4） */
import { computed, onBeforeUnmount, ref } from 'vue'
import { extractErrorMessage } from '../api/client'
import { fetchSpeechCapabilities, transcribeAudio } from '../api/speech'
import { createRecorder } from '../utils/audioRecord'
import { createTtsPlayer } from '../utils/ttsPlayer'
import { notify } from './useNotice'

/** 取浏览器实现的语音识别构造器；不支持时返回 null（入口据此隐藏） */
function getSpeechRecognition() {
  if (typeof window === 'undefined') return null
  return window.SpeechRecognition || window.webkitSpeechRecognition || null
}

/** Web Speech API 只在安全上下文可用：HTTPS 或 localhost / 127.0.0.1 */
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

const MIC_ERROR_MESSAGES = {
  NotAllowedError: '麦克风权限被拒绝，请在浏览器地址栏允许麦克风后重试',
  NotFoundError: '没有检测到麦克风，请检查设备',
  NotReadableError: '麦克风被其他程序占用，请关闭后重试',
}

/** getUserMedia 的失败原因只有 `name` 可读，转成可操作的中文提示 */
function micErrorText(error) {
  return MIC_ERROR_MESSAGES[error?.name] || '无法开始录音，请检查麦克风权限'
}

/** 服务端转写的失败分流：503 是服务暂时不可用（可重试），422 是音频本身不合要求， */
function asrErrorText(error) {
  if (error?.response?.status === 503) return '语音服务暂时不可用，请稍后重试'
  if (error?.response?.status === 422) return extractErrorMessage(error, '录音无法识别，请重新录制')
  return extractErrorMessage(error, '语音转写失败，请稍后重试')
}

// 引擎能力只取一次；未返回前按浏览器处理，避免入口闪烁
const engines = ref({ tts: 'browser', asr: 'browser' })
let enginesLoaded = false

/** 加载Engines信息 */
function loadEngines() {
  // 只在浏览器端探测：Node 侧（SSR 守卫）没有同源 API，发请求只会拿到失败后的兜底值
  if (enginesLoaded || typeof window === 'undefined') return
  enginesLoaded = true
  fetchSpeechCapabilities().then((value) => {
    engines.value = value
  })
}

// 多个气泡共享同一个播放器：TTS 只有一路音频，切换朗读必须先停掉上一段
let player = null
let speakingOwner = null

/** 获取Player信息 */
function getPlayer() {
  if (!player) player = createTtsPlayer()
  return player
}

/** releaseSpeakingOwner信息 */
function releaseSpeakingOwner() {
  if (speakingOwner) speakingOwner()
  speakingOwner = null
}

/** 语音输入与播报：按引擎分流，两条路径共用同一套能力检测与导出形状 */
export function useSpeech() {
  loadEngines()

  const asrSupported = computed(() => {
    const engine = engines.value.asr
    if (engine === 'none') return false
    // DeepSeek ASR 用 getUserMedia 采集，与 Web Speech 一样要求安全上下文
    if (engine === 'deepseek') {
      return isSecureSpeechContext() && !!navigator.mediaDevices?.getUserMedia
    }
    return isSecureSpeechContext() && !!getSpeechRecognition()
  })
  const ttsSupported = computed(() => {
    const engine = engines.value.tts
    if (engine === 'none') return false
    // DeepSeek TTS 只依赖 WebSocket 与 Web Audio，不要求安全上下文
    if (engine === 'deepseek') return typeof window !== 'undefined'
    return typeof window !== 'undefined' && 'speechSynthesis' in window
  })

  const listening = ref(false)
  const transcribing = ref(false)
  const speaking = ref(false)
  const error = ref('')

  let recognition = null
  let gotResult = false
  let stoppedByUser = false
  // Chrome 下 `SpeechSynthesisUtterance` 若没有外部引用，可能在播报结束前被回收， `onend` 不再触发，`speaking` 会永远停在 true
  let currentUtterance = null

  // 进行中的录音会话；`getUserMedia` 授权期间用户可能已经点了停止，取消标记让迟到的音频流立即释放
  let recorderSession = null

  /** 释放麦克风并放弃这段录音（卸载或重新开始录音时使用） */
  function discardRecorder() {
    const session = recorderSession
    recorderSession = null
    listening.value = false
    if (!session) return
    session.cancelled = true
    session.recorder.cancel()
  }

  /** 整段转写：成功交回文本，失败写 `error`；两种情况都收口 `transcribing`
   * @param blob 参数值
   * @param onResult 参数值
   */
  async function runTranscription(blob, onResult) {
    transcribing.value = true
    error.value = ''
    try {
      const result = await transcribeAudio(blob)
      const text = String(result?.text || '').trim()
      if (!text) {
        error.value = '没有识别到语音，请靠近麦克风再试一次'
        return
      }
      onResult(text, true)
    } catch (e) {
      error.value = asrErrorText(e)
    } finally {
      transcribing.value = false
    }
  }

  /** DeepSeek ASR：录音整段上传，转写结果以 `isFinal=true` 一次交回
   * @param onResult 参数值
   */
  function beginRecognition(onResult) {
    discardRecorder()
    stopSpeaking()
    error.value = ''
    const session = { cancelled: false, onResult, recorder: null }
    const recorder = createRecorder({
      onMaxDuration: (blob) => {
        // 到时自动停止也与手动停止走同一条转写路径，否则整段录音被丢弃
        if (session.cancelled || recorderSession !== session) return
        recorderSession = null
        listening.value = false
        runTranscription(blob, session.onResult)
      },
    })
    session.recorder = recorder
    recorderSession = session
    listening.value = true
    recorder
      .start()
      .then(() => {
        if (session.cancelled) recorder.cancel()
      })
      .catch((e) => {
        if (session.cancelled || recorderSession !== session) return
        recorderSession = null
        listening.value = false
        error.value = micErrorText(e)
      })
    return true
  }

  /** 停止录音并转写；采集尚未真正开始时标记取消，迟到的音频流会被释放 */
  function stopRecognition() {
    const session = recorderSession
    if (!session) return
    recorderSession = null
    listening.value = false
    session.recorder.stop().then((blob) => {
      if (!blob) {
        session.cancelled = true
        return
      }
      runTranscription(blob, session.onResult)
    })
  }

  /** 开始听写，转写文本交给 `onResult`
   * @param onResult 参数值
   * @param lang 参数值
   */
  function startListening(onResult, lang = 'zh-CN') {
    if (engines.value.asr === 'deepseek') return beginRecognition(onResult)

    const Recognition = getSpeechRecognition()
    if (!Recognition) {
      error.value = '当前浏览器不支持语音输入'
      return false
    }
    error.value = ''
    gotResult = false
    stoppedByUser = false
    stopSpeaking()
    // 上一次识别若还在跑，先摘掉回调再中止；否则它的 `onend` 会把新一次识别的 `listening` 置回 false
    if (recognition) {
      recognition.onresult = null
      recognition.onerror = null
      recognition.onend = null
      try {
        recognition.abort()
      } catch {
        /** 已经结束 */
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
      // `SpeechRecognitionResultList` 是类数组而不是数组：部分浏览器不实现 `Symbol.iterator`，用 `for...of` 会直接抛错，必须按下标遍历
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
      // "no-speech" 与 "aborted" 是用户的正常操作结果，不是故障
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

  /** 停止听写，返回结果是否稍后异步交付：deepseek 的转写要等录音上传完才回来（true）， */
  function stopListening() {
    if (engines.value.asr === 'deepseek') {
      stopRecognition()
      return true
    }

    stoppedByUser = true
    if (recognition) {
      try {
        recognition.stop()
      } catch {
        /** 已经停了 */
      }
    }
    listening.value = false
    return false
  }

  /** 朗读结束（正常或出错）统一复位；播放器回调可能来自切换朗读后的上一段 */
  function finishSpeaking() {
    speaking.value = false
    if (speakingOwner === finishSpeaking) speakingOwner = null
  }

  /** DeepSeek 流式合成：整段文本交给模块级播放器，音频在 finish_text 后陆续回传
   * @param text 参数值
   */
  function speakStreaming(text) {
    stopSpeaking()
    error.value = ''
    speakingOwner = finishSpeaking
    speaking.value = true
    const accepted = getPlayer().speak(text, {
      onEnd: finishSpeaking,
      onError: (message) => {
        const failure = message || '语音合成失败'
        error.value = failure
        // 气泡没有朗读错误的展示位，必须经全站唯一轻提示入口告知用户
        notify(failure, 'error')
        finishSpeaking()
      },
    })
    if (!accepted) finishSpeaking()
    return accepted
  }

  /** 朗读 `text`：引擎是 deepseek 时走流式合成，否则用浏览器 Web Speech
   * @param text 参数值
   * @param lang 参数值
   */
  function speak(text, lang = 'zh-CN') {
    if (!ttsSupported.value || !text) return false
    if (engines.value.tts === 'deepseek') return speakStreaming(text)
    stopSpeaking()

    const plain = String(text)
      .replace(/```[\s\S]*?```/g, '（代码块已省略）')
      .replace(/`([^`]*)`/g, '$1')
      .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
      // 引用角标是界面导航信息，读屏时逐条念「参考 1」会打断正文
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

  /**
   * 停止Speaking信息
   */
  function stopSpeaking() {
    if (engines.value.tts === 'deepseek') {
      // 关闭 WS 与 AudioContext；上一段的 `speaking` 由 owner 复位
      getPlayer().stop()
      releaseSpeakingOwner()
      speaking.value = false
      return
    }

    if (ttsSupported.value) {
      try {
        window.speechSynthesis.cancel()
      } catch {
        /** 忽略 */
      }
    }
    currentUtterance = null
    speaking.value = false
  }

  onBeforeUnmount(() => {
    // 卸载时释放麦克风；录音已交出的那段仍会转写，只是不再占用设备
    discardRecorder()
    stopListening()
    stopSpeaking()
  })

  return {
    asrSupported,
    ttsSupported,
    listening,
    transcribing,
    speaking,
    error,
    startListening,
    stopListening,
    speak,
    stopSpeaking,
  }
}
