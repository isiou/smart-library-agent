/** SSE 帧解析（纯函数，供 api/chat.js 与守卫脚本共用）
 * @param rawFrame 参数值
 */
export function parseFrame(rawFrame) {
  let event = 'message'
  const dataLines = []

  for (const rawLine of rawFrame.split('\n')) {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (!line || line.startsWith(':')) continue // 空行，或注释/心跳
    if (line.startsWith('event:')) {
      event = line.slice(6).trim()
    } else if (line.startsWith('data:')) {
      dataLines.push(line.slice(5).replace(/^ /, ''))
    }
  }

  if (dataLines.length === 0) return null
  try {
    return { event, data: JSON.parse(dataLines.join('\n')) }
  } catch {
    return null // 无法解析的帧直接跳过，绝不能让整条流断掉
  }
}

/** 从缓冲区中切出所有完整帧并派发，返回剩余的不完整尾部 */
export function drainFrames(buffer, dispatch) {
  let rest = buffer.replace(/\r\n/g, '\n')
  let boundary = rest.indexOf('\n\n')
  while (boundary !== -1) {
    dispatch(rest.slice(0, boundary))
    rest = rest.slice(boundary + 2)
    boundary = rest.indexOf('\n\n')
  }
  return rest
}
