/**
 * 后台任务轮询：提交返回 task_id，轮询管理员任务状态直到完成/失败/中断。
 *
 * 同一 key 重复提交返回 409，此时后端会带回当前 task_id；这里改为继续轮询
 * 那个任务，不重复发起。
 *
 * `start()` 在到达终态后才 resolve，调用方的 `finally` 才会解除“任务进行中”
 * 的本地标志；只在首次轮询后返回会让按钮提前恢复可点。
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
  const activeTaskId = ref('')

  let timer = null
  let timerResolve = null
  let stopped = false
  let deadline = 0
  let generation = 0

  function clearTimer() {
    if (timer !== null) {
      clearTimeout(timer)
      timer = null
    }
    if (timerResolve) {
      const resolve = timerResolve
      timerResolve = null
      resolve()
    }
  }

  function stop() {
    stopped = true
    generation += 1
    running.value = false
    clearTimer()
  }

  function sleep(ms) {
    return new Promise((resolve) => {
      timerResolve = resolve
      timer = setTimeout(() => {
        timer = null
        timerResolve = null
        resolve()
      }, ms)
    })
  }

  async function poll(taskId, options = {}, run = generation) {
    if (!taskId || stopped || run !== generation) return null
    activeTaskId.value = taskId

    while (!stopped && run === generation) {
      if (Date.now() >= deadline) {
        running.value = false
        error.value = '任务等待超时，请稍后刷新状态'
        await options.onError?.(new Error(error.value), task.value)
        return null
      }
      try {
        const data = await getTask(taskId)
        if (stopped || run !== generation) return null
        task.value = data

        if (data?.status === 'done') {
          running.value = false
          error.value = ''
          clearTimer()
          await options.onDone?.(data.result, data)
          return data
        }
        if (data?.status === 'failed' || data?.status === 'interrupted') {
          running.value = false
          error.value =
            data.error || (data.status === 'interrupted' ? '任务因服务重启而中断' : '任务执行失败')
          clearTimer()
          await options.onError?.(new Error(error.value), data)
          return data
        }
      } catch (e) {
        if (stopped || run !== generation) return null
        running.value = false
        error.value = extractErrorMessage(e, '读取任务状态失败')
        clearTimer()
        await options.onError?.(e, task.value)
        return null
      }
      await sleep(interval)
    }
    return null
  }

  async function start(submitFn, options = {}) {
    stop()
    const run = ++generation
    stopped = false
    running.value = true
    error.value = ''
    task.value = null
    deadline = Date.now() + timeout
    try {
      const ack = await submitFn()
      if (stopped || run !== generation) return null
      const taskId = ack?.task_id
      if (!taskId) throw new Error('任务未返回 task_id')
      return await poll(taskId, options, run)
    } catch (e) {
      if (stopped || run !== generation) return null
      const currentTaskId = e?.response?.data?.task_id
      if (e?.response?.status === 409 && currentTaskId) {
        return await poll(currentTaskId, options, run)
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
