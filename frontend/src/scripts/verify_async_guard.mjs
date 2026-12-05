// useAsyncGuard 并发守卫，loading 不能在还有请求在途时提前结束
import assert from 'node:assert/strict'
import { createServer } from 'vite'

const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
  // 只需要 SSR 加载一个纯 composable，不要让依赖预扫描在 close 后继续跑
  optimizeDeps: { noDiscovery: true },
})

try {
  const { useAsyncGuard } = await server.ssrLoadModule('/src/composables/useAsyncGuard.js')

  /** deferred信息 */
  function deferred() {
    let resolve
    let reject
    const promise = new Promise((res, rej) => {
      resolve = res
      reject = rej
    })
    return { promise, resolve, reject }
  }

  // 两个非 latest 请求并发，先完成一个时 loading 必须仍为 true
  const guard = useAsyncGuard('失败')
  const a = deferred()
  const b = deferred()
  const pa = guard.run(() => a.promise)
  const pb = guard.run(() => b.promise)
  a.resolve('a')
  assert.equal(await pa, 'a')
  assert.equal(guard.loading.value, true, '还有请求在途时 loading 不能提前结束')
  b.resolve('b')
  assert.equal(await pb, 'b')
  assert.equal(guard.loading.value, false)

  // latest 模式下旧请求的结果必须丢弃，新请求完成后才复位
  const latest = useAsyncGuard('失败')
  const l1 = deferred()
  const l2 = deferred()
  const p1 = latest.run(() => l1.promise, { latest: true })
  const p2 = latest.run(() => l2.promise, { latest: true })
  l1.resolve('old')
  assert.equal(await p1, undefined)
  assert.equal(latest.loading.value, true)
  l2.resolve('new')
  assert.equal(await p2, 'new')
  assert.equal(latest.loading.value, false)

  // latest 反向完成，新请求先回而旧请求最后回时 loading 仍必须复位
  const reverse = useAsyncGuard('失败')
  const oldRequest = deferred()
  const newRequest = deferred()
  const oldPromise = reverse.run(() => oldRequest.promise, { latest: true })
  const newPromise = reverse.run(() => newRequest.promise, { latest: true })
  newRequest.resolve('new')
  assert.equal(await newPromise, 'new')
  assert.equal(reverse.loading.value, true, '旧请求仍在途时 loading 不能提前结束')
  oldRequest.resolve('old')
  assert.equal(await oldPromise, undefined, '旧 latest 结果必须丢弃')
  assert.equal(reverse.loading.value, false, '旧 latest 最后完成时 loading 必须复位')

  // 不同 latestKey 互不淘汰，列表和图谱可以同时刷新
  const keyed = useAsyncGuard('失败')
  const listRequest = deferred()
  const graphRequest = deferred()
  const listPromise = keyed.run(() => listRequest.promise, { latest: true, latestKey: 'list' })
  const graphPromise = keyed.run(() => graphRequest.promise, { latest: true, latestKey: 'graph' })
  listRequest.resolve('list')
  graphRequest.resolve('graph')
  assert.equal(await listPromise, 'list')
  assert.equal(await graphPromise, 'graph')

  // 失败路径必须复位 loading 并给出文案
  const failed = useAsyncGuard('兜底')
  await failed.run(async () => {
    throw new Error('boom')
  })
  assert.equal(failed.loading.value, false)
  assert.equal(failed.error.value, 'boom')

  console.log('[OK] useAsyncGuard（并发 loading / latest 丢弃 / 反向完成 / latestKey / 失败复位）')
} finally {
  await server.close()
}
