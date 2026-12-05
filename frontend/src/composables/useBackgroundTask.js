/** 后台任务轮询：提交返回 task_id，轮询管理员任务状态直到完成/失败/中断 */
import { computed, onBeforeUnmount, ref } from 'vue'
import { extractErrorMessage } from '../api/client'
import { getTask } from '../api/tasks'

const DEFAULT_INTERVAL = 1500
const DEFAULT_TIMEOUT = 30 * 60 * 1000

const STATUS_LABELS = {
  pending: '等待中',
  // `waiting` 是 `pending` 的兼容别名，避免仍以它初始化的调用点显示成空白
  waiting: '等待中',
  running: '执行中',
  done: '已完成',
  failed: '失败',
  interrupted: '已中断',
  timeout: '超时',
}

/** 后台长任务：提交后轮询到终态，返回任务快照、运行标志与耗时 */
export function useBackgroundTask({ interval = DEFAULT_INTERVAL, timeout = DEFAULT_TIMEOUT } = {}) {
  const task = ref(null)
  const running = ref(false)
  const error = ref('')
  const activeTaskId = ref('')
  const status = ref('waiting')
  const elapsed = ref(0)
  const statusLabel = computed(() => STATUS_LABELS[status.value] || STATUS_LABELS.waiting)

  let timer = null
  let timerResolve = null
  let stopped = false
  // 直接 poll() 接管已在运行的任务时没有提交方，不设超时（Infinity）； start() 会把它改写成「now + timeout」
  let deadline = Number.POSITIVE_INFINITY
  let generation = 0
  let startedAt = 0
  let elapsedTimer = null

  /** 任务快照读取：默认走管理员任务表；提供 pollFn 时由调用方自带 */
  async function readSnapshot(taskId, options) {
    if (!options.pollFn) return getTask(taskId)
    const raw = await options.pollFn(taskId)
    if (!raw || typeof raw !== 'object' || !raw.status) {
      throw new Error('任务快照缺少 status 字段')
    }
    return normalizeSnapshot(raw)
  }

  /** 字段归一化适配层：把 pollFn 的快照对齐成 BackgroundTaskOut 的形状，之后的 */
  function normalizeSnapshot(raw) {
    const progress =
      typeof raw.progress === 'number'
        ? raw.progress
        : Number.isFinite(raw.done) && raw.total
          ? Math.min(100, Math.round((raw.done / raw.total) * 100))
          : 0
    return { result: null, error: null, ...raw, progress }
  }

  /** 秒表只由终态定格一次；之后再调（如 start 前的 stop）不会让耗时继续增长 */
  function stopElapsed() {
    if (elapsedTimer === null) return
    clearInterval(elapsedTimer)
    elapsedTimer = null
    elapsed.value = Math.floor((Date.now() - startedAt) / 1000)
  }

  /** 启动Elapsed信息 */
  function startElapsed() {
    stopElapsed()
    startedAt = Date.now()
    elapsed.value = 0
    elapsedTimer = setInterval(() => {
      elapsed.value = Math.floor((Date.now() - startedAt) / 1000)
    }, 1000)
  }

  /** 进入执行中：start 与 poll 都会调，已在计时则不重复 */
  function markRunning() {
    if (status.value === 'running' && elapsedTimer !== null) return
    status.value = 'running'
    startElapsed()
  }

  /** 终态：定格耗时并写状态标签，不改 resolve 时机 */
  function settle(next) {
    status.value = next
    stopElapsed()
  }

  /** 清空Timer信息 */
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

  /** 停止信息 */
  function stop() {
    stopped = true
    generation += 1
    running.value = false
    activeTaskId.value = ''
    stopElapsed()
    if (status.value === 'running') status.value = 'interrupted'
    clearTimer()
  }

  /** sleep信息 */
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

  /**
   * poll信息
   *
   * @param taskId 参数值
   * @param options 参数值
   * @param run 参数值
   *
   * @returns 处理结果
   */
  async function poll(taskId, options = {}, run = generation) {
    if (!taskId || stopped || run !== generation) return null
    // 同一任务已在轮询中就复用现有循环，再起一条会让同一份终态回调两次
    if (activeTaskId.value === taskId && running.value) return null
    activeTaskId.value = taskId
    // 直接 poll() 接管已有任务时 `start()` 没有跑过，这里必须同步置位， 否则调用方按 `running` 禁用的按钮会一直可点，去重条件也永不成立
    running.value = true
    markRunning()

    while (!stopped && run === generation) {
      if (Date.now() >= deadline) {
        running.value = false
        error.value = '任务等待超时，请稍后刷新状态'
        settle('timeout')
        // 超时后最后一份快照不可信（状态多半还停在 running）：清空，别让 调用方的「任务进行中」判断挂在过期快照上
        task.value = null
        await options.onError?.(new Error(error.value), null)
        return null
      }
      try {
        const data = await readSnapshot(taskId, options)
        if (stopped || run !== generation) return null
        task.value = data

        if (data?.status === 'done') {
          running.value = false
          error.value = ''
          settle('done')
          clearTimer()
          await options.onDone?.(data.result, data)
          return data
        }
        if (data?.status === 'failed' || data?.status === 'interrupted') {
          running.value = false
          error.value =
            data.error || (data.status === 'interrupted' ? '任务因服务重启而中断' : '任务执行失败')
          settle(data.status === 'interrupted' ? 'interrupted' : 'failed')
          clearTimer()
          await options.onError?.(new Error(error.value), data)
          return data
        }
      } catch (e) {
        if (stopped || run !== generation) return null
        running.value = false
        error.value = extractErrorMessage(e, '读取任务状态失败')
        settle('failed')
        clearTimer()
        // 轮询失败（含进程重启后的 404）时快照停在 running：清空才能让调用方 解锁「任务进行中」的按钮；仍在前台运行的任务会被再次发现
        task.value = null
        await options.onError?.(e, null)
        return null
      }
      await sleep(interval)
    }
    return null
  }

  /**
   * 启动信息
   *
   * @param submitFn 参数值
   * @param options 参数值
   *
   * @returns 处理结果
   */
  async function start(submitFn, options = {}) {
    stop()
    const run = ++generation
    stopped = false
    running.value = true
    error.value = ''
    task.value = null
    deadline = Date.now() + timeout
    markRunning()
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
      settle('failed')
      await options.onError?.(e, null)
      return null
    }
  }

  onBeforeUnmount(stop)

  return { task, running, error, start, poll, stop, activeTaskId, elapsed, statusLabel }
}
