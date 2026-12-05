#!/usr/bin/env node
/** 音频守卫：WAV 头字段、计费字符口径，以及播放收尾、录音静音与开发代理升级的源码不变量 */
import fs from 'node:fs'
import path from 'node:path'

import { encodeWav, billingChars } from '../src/utils/audioRecord.js'

const args = process.argv.slice(2)
const rootArg = args.indexOf('--root')
// 默认守住本仓库；`--root` 指向副本时用于验证断言本身不是恒真
const root = rootArg >= 0 ? path.resolve(args[rootArg + 1]) : path.resolve(import.meta.dirname, '..')
const read = (name) => fs.readFileSync(path.join(root, name), 'utf8')

let failures = 0
/** 检查信息 */
function check(name, ok) {
  if (!ok) {
    failures += 1
    console.error(`[XX] ${name}`)
  } else {
    console.log(`[OK] ${name}`)
  }
}

// 取 `ws.onXxx = () => {...}` 的处理体，避免用整文件正则误判到别处
/**
 * handlerBody信息
 *
 * @param source 参数值
 * @param name 参数值
 *
 * @returns 处理结果
 */
function handlerBody(source, name) {
  const start = source.indexOf(`ws.${name} = () =>`)
  if (start < 0) return ''
  const open = source.indexOf('{', start)
  if (open < 0) return ''
  let depth = 0
  for (let index = open; index < source.length; index += 1) {
    if (source[index] === '{') depth += 1
    else if (source[index] === '}') {
      depth -= 1
      if (depth === 0) return source.slice(open, index + 1)
    }
  }
  return ''
}

const samples = new Float32Array([0, 0.5, -0.5, 1, -1])
const blob = encodeWav(samples, 16000)
const view = new DataView(await blob.arrayBuffer())
const tag = (offset) =>
  String.fromCharCode(
    view.getUint8(offset),
    view.getUint8(offset + 1),
    view.getUint8(offset + 2),
    view.getUint8(offset + 3),
  )
check('RIFF/WAVE 头', tag(0) === 'RIFF' && tag(8) === 'WAVE')
check(
  'fmt  PCM 单声道 16 位',
  view.getUint16(20, true) === 1 && view.getUint16(22, true) === 1 && view.getUint16(34, true) === 16,
)
check('采样率与字节率', view.getUint32(24, true) === 16000 && view.getUint32(28, true) === 32000)
check('data 长度', view.getUint32(40, true) === samples.length * 2)
check('峰值截断', view.getInt16(44 + 6, true) === 32767 && view.getInt16(44 + 8, true) === -32768)
check('计费字符：汉字 2 其余 1', billingChars('a你') === 3 && billingChars('hi 5') === 4)

const ttsSource = read('src/utils/ttsPlayer.js')
const recordSource = read('src/utils/audioRecord.js')
const viteSource = read('vite.config.js')

// 回归绊线：后端转发 finish 后立刻断开连接，onclose 抢先 cleanup 会截断已调度未播完的音频
const onClose = handlerBody(ttsSource, 'onclose')
check('onmessage finish 置位 finished', /event === 'finish'[\s\S]*finished = true/.test(ttsSource))
check('onclose 已收到 finish 时不清理', /finished/.test(onClose) && /return/.test(onClose))
// 回归绊线：无帧关闭（坏令牌、首帧非 start、上游中断）曾报成播放成功，UI 零音频且按钮失效
check(
  'onclose 异常关闭报错不谎报结束',
  /cleanup\(\)/.test(onClose) &&
    /onError\?\.\('朗读连接中断，请重试'\)/.test(onClose) &&
    !/onEnd/.test(onClose),
)

// 回归绊线：processor 直连 destination 会把麦克风声音外放给扬声器
check(
  '录音经 gain=0 触发采集且不外放',
  /gain\.gain\.value = 0/.test(recordSource) &&
    /processor\.connect\(gain\)/.test(recordSource) &&
    !/processor\.connect\(ctx\.destination\)/.test(recordSource),
)
check('teardown 断开 gain 节点', /if \(gain\) gain\.disconnect\(\)/.test(recordSource))
// 回归绊线：到时自动 stop() 丢弃 Blob，用户随后点停止只能拿到 null
check(
  '超时停止把录音交给 onMaxDuration',
  /onMaxDuration\?\.\(blob\)/.test(recordSource) && !/if \(recording\) stop\(\)/.test(recordSource),
)

// 回归绊线：开发期 /api 代理缺 ws 时不转发 Upgrade，同源 TTS WebSocket 直接握手失败
check('/api 代理转发 WebSocket 升级', /ws:\s*true/.test(viteSource))

if (failures > 0) process.exit(1)
console.log('audio guards passed')
