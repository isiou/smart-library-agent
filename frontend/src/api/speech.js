/** 语音能力探测、ASR 上传与 TTS WebSocket 地址 */
import client, { uploadTimeoutForSize } from './client'
import config from '../config'

let capabilitiesPromise = null

/**
 * 抓取SpeechCapabilities信息
 *
 * @returns 处理结果
 */
export function fetchSpeechCapabilities() {
  if (!capabilitiesPromise) {
    capabilitiesPromise = client
      .get('/speech/capabilities')
      .then((res) => res.data)
      .catch((e) => {
        console.warn('语音能力探测失败，回退浏览器实现', e)
        return { tts: 'browser', asr: 'browser' }
      })
  }
  return capabilitiesPromise
}

/** transcribeAudio信息 */
export function transcribeAudio(blob, filename = 'speech.wav') {
  const form = new FormData()
  form.append('file', blob, filename)
  return client
    .post('/speech/asr', form, { timeout: uploadTimeoutForSize(blob.size) })
    .then((res) => res.data)
}

/** ttsWebSocketUrl信息 */
export function ttsWebSocketUrl() {
  const base = config.apiBaseUrl.startsWith('http')
    ? config.apiBaseUrl
    : `${window.location.origin}${config.apiBaseUrl}`
  return `${base.replace(/^http/, 'ws')}/speech/tts`
}
