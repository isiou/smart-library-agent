// SSE 帧解析守卫，覆盖分帧、CRLF、多行 data 与坏 JSON
import assert from 'node:assert/strict'

import { drainFrames, parseFrame } from '../src/utils/sse.js'

assert.deepEqual(parseFrame('event: token\ndata: {"text":"你好"}'), {
  event: 'token',
  data: { text: '你好' },
})
assert.deepEqual(parseFrame('event: token\r\ndata: {"text":"你好"}'), {
  event: 'token',
  data: { text: '你好' },
})
assert.deepEqual(parseFrame('event: token\ndata: {"text":"a"}\ndata: '), {
  event: 'token',
  data: { text: 'a' },
})
assert.equal(parseFrame('event: token\ndata: {bad json'), null)
assert.equal(parseFrame('event: ping\n: heartbeat'), null)

/** collect信息 */
function collect(chunks) {
  const frames = []
  let buffer = ''
  for (const chunk of chunks) {
    buffer = drainFrames(buffer + chunk, (raw) => frames.push(parseFrame(raw)))
  }
  if (buffer.trim()) frames.push(parseFrame(buffer))
  return frames
}

const lf = collect(['event: token\ndata: {"text":"a"}\n', '\nevent: done\ndata: {"full_response":"a"}\n\n'])
assert.deepEqual(lf, [
  { event: 'token', data: { text: 'a' } },
  { event: 'done', data: { full_response: 'a' } },
])

const crlf = collect([
  'event: token\r\ndata: {"text":"a"}\r\n',
  '\r\nevent: title\r\ndata: {"title":"标题"}\r\n\r\n',
])
assert.deepEqual(crlf, [
  { event: 'token', data: { text: 'a' } },
  { event: 'title', data: { title: '标题' } },
])

const tail = collect(['event: token\ndata: {"text":"半截"}'])
assert.deepEqual(tail, [{ event: 'token', data: { text: '半截' } }])

console.log('[OK] SSE 分帧（LF / CRLF / 分块 / 尾帧 / 坏 JSON）')
