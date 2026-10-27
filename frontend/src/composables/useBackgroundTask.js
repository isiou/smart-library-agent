/**
 * 后台任务轮询：提交返回 task_id，轮询管理员任务状态直到完成/失败/中断。
 *
 * 同一 key 重复提交返回 409，此时后端会带回当前 task_id；这里改为继续轮询
 * 那个任务，不重复发起。
 */
import { onBeforeUnmount, ref } from 'vue'
import { extractErrorMessage } from '../api/client'
import { getTask } from '../api/tasks'

const DEFAULT_INTERVAL = 1500
const DEFAULT_TIMEOUT = 30 * 60 * 1000

export function useBackgroundTask({ interval = DEFAULT_INTERVAL, timeout = DEFAULT_TIMEOUT } = {}) {
  const task = ref(null)
  const running = ref(false)
  const error = ref('')
  let timer = null
  let stopped = false
  let deadline = 0
  const activeTaskId = ref('')

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
  }

  function stop() {
    stopped = true
    clearTimer()
  }

  async function schedule(taskId, options) {
    clearTimer()
    if (stopped) return
    if (Date.now() >= deadline) {
      running.value = false
      error.value = '任务等待超时，请稍后刷新状态'
      await options?.onError?.(new Error(error.value), null)
      return
    }
    timer = setTimeout(() => poll(taskId, options), interval)
  }

  async function poll(taskId, options = {}) {
    if (!taskId || stopped) return null
    activeTaskId.value = taskId
    try {
      const data = await getTask(taskId)
      task.value = data
      if (data?.status === 'done') {
        running.value = false
        clearTimer()
        await options.onDone?.(data.result, data)
        return data
      }
      if (data?.status === 'failed' || data?.status === 'interrupted') {
        running.value = false
        clearTimer()
        error.value = data.error || (data.status === 'interrupted' ? '任务因服务重启而中断' : '任务执行失败')
        await options.onError?.(new Error(error.value), data)
        return data
      }
      await schedule(taskId, options)
      return data
    } catch (e) {
      running.value = false
      clearTimer()
      error.value = extractErrorMessage(e, '读取任务状态失败')
      await options.onError?.(e, task.value)
      return null
    }
  }

  async function start(submitFn, options = {}) {
    stop()
    stopped = false
    running.value = true
    error.value = ''
    task.value = null
    deadline = Date.now() + timeout
    try {
      const ack = await submitFn()
      const taskId = ack?.task_id
      if (!taskId) throw new Error('任务未返回 task_id')
      return await poll(taskId, options)
    } catch (e) {
      const currentTaskId = e?.response?.data?.task_id
      if (e?.response?.status === 409 && currentTaskId) {
        return await poll(currentTaskId, options)
      }
      running.value = false
      error.value = extractErrorMessage(e, '提交任务失败')
      await options.onError?.(e, null)
      return null
    }
  }

  onBeforeUnmount(stop)

  return { task, running, error, start, poll, stop, activeTaskId }
}
