/**
 * 用 SSR 真正执行组件，抓出「构建能过、运行时才炸」的错误。
 *
 * ## 为什么需要它
 *
 * 模板里引用一个脚本中不存在的标识符时：**构建照样通过**，Vue 只在运行时往控制台
 * 打一行警告，页面上那块直接变空白。实测踩到过 —— 重构 `GraphCanvas` 时把
 * `layoutStats` 换成了 `overlapsRemaining`，模板漏改一处，整个图谱区域渲染成空，
 * 而 `npm run build` 和 `ruff` 都是绿的。
 *
 * 它同时解释了另外两个看似无关的症状：子组件渲染抛错会中断父组件的 patch，
 * 于是「切到图谱 tab 没反应」「详情抽展的关闭按钮没反应」都一起出现了。
 * **一个渲染错误可以让三个不相干的功能同时看起来坏掉。**
 *
 * ## Teleport 的内容不在主 HTML 里
 *
 * 弹窗外壳统一走 `BaseModal`，它 Teleport 到 body。`renderToString(app)` 的返回值
 * 里只剩一对锚点注释 —— 弹窗内部一个字符都看不到，检查会退化成「只验证没有抛错」。
 * 所以要把 SSR 上下文的 `teleports` 拼回去；只传 app 不传上下文是静默失效的写法。
 *
 * 用法：node scripts/verify_components_render.mjs
 */

import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import path from 'node:path'
import { createPinia, setActivePinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { createServer } from 'vite'

// 组件里的 auth store 会读 localStorage，而 Node 没有这个 API。
// 给一个最小实现即可 —— 这里要验证的是模板能不能渲染出画布，
// 不是登录态本身。
if (typeof globalThis.localStorage === 'undefined') {
  const store = new Map()
  globalThis.localStorage = {
    getItem: (key) => (store.has(key) ? store.get(key) : null),
    setItem: (key, value) => store.set(key, String(value)),
    removeItem: (key) => store.delete(key),
    clear: () => store.clear(),
  }
}

const STUB = path.resolve('scripts/stubs/specialCollectionApi.mjs')

const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
  resolve: {
    alias: [
      // 把真实的 API 模块换成打桩实现，这样页面能拿到「有数据」的分支。
      // 不打桩的话接口在 Node 里必然失败，走到的是空状态分支 ——
      // 而那个分支恰恰掩盖了要测的 bug。
      // 必须匹配**整个**说明符。只匹配尾部的话 Vite 会保留相对前缀，
      // 解析出 `../../api/D:/...` 这种畸形路径。
      { find: /^.*\/api\/specialCollection$/, replacement: STUB },
    ],
  },
})

let failed = 0

async function render(label, modulePath, props, expect, setup, forbid = []) {
  const errors = []
  const origError = console.error
  const origWarn = console.warn
  console.error = (...a) => errors.push(a.map(String).join(' '))
  console.warn = (...a) => errors.push(a.map(String).join(' '))

  let html = null
  let thrown = null
  try {
    const mod = await server.ssrLoadModule(modulePath)
    const app = createSSRApp(mod.default, props)
    // 依赖 vue-router 的页面需要真实路由实例，否则 useRoute() 取不到东西
    if (setup) await setup(app)
    // **Teleport 的内容不在主 HTML 里。** 弹窗外壳（`BaseModal`）统一 Teleport 到
    // body，于是 `renderToString()` 的返回值里只剩一对锚点注释 —— 打开态的头部与
    // 关闭按钮一个都看不到，检查会静默退化成「只验证没有抛错」。
    // 第二参数是 SSR 上下文，Teleport 的内容按目标选择器收在 `teleports` 里。
    const ssrContext = {}
    const main = await renderToString(app, ssrContext)
    const teleported = Object.values(ssrContext.teleports || {}).filter((s) => typeof s === 'string')
    html = main + teleported.join('')
  } catch (e) {
    thrown = e
  } finally {
    console.error = origError
    console.warn = origWarn
  }

  const name = modulePath.split('/').pop()
  if (thrown) {
    failed += 1
    console.log(`  FAIL ${label}（${name}）`)
    console.log(`       ${thrown.message}`)
    const frame = String(thrown.stack || '')
      .split('\n')
      .find((l) => l.includes('.vue'))
    if (frame) console.log(`       ${frame.trim()}`)
    return
  }

  // Vue 把渲染错误记在 errors 里；没抛出但也没渲染出内容同样算失败
  const vueErrors = errors.filter((e) => /Unhandled error|Cannot read|is not a function|undefined/.test(e))
  const missing = expect.filter((probe) => !html.includes(probe))
  const present = forbid.filter((probe) => html.includes(probe))

  if (vueErrors.length || missing.length || present.length) {
    failed += 1
    console.log(`  FAIL ${label}（${name}）`)
    for (const e of vueErrors) console.log(`       ${e.slice(0, 160)}`)
    for (const m of missing) console.log(`       缺少预期内容: ${m}`)
    for (const p of present) console.log(`       不应出现的内容: ${p}`)
    return
  }

  console.log(`  OK   ${label}（${name}，${html.length} 字符）`)
}

async function setupRole(role) {
  return async (app) => {
    const pinia = createPinia()
    setActivePinia(pinia)
    app.use(pinia)
    const { useAuthStore } = await server.ssrLoadModule('/src/stores/auth.js')
    useAuthStore().user = { role, username: role }
  }
}

const nodes = [
  { id: 'person:甲', kind: 'person', degree: 3 },
  { id: 'org:乙', kind: 'org', degree: 2 },
  { id: 'work:丙', kind: 'work', degree: 1 },
  { id: 'time:2020', kind: 'time', degree: 1 },
]
const edges = [
  { source: 'person:甲', target: 'org:乙', label: '任职于', evidence: '依据一' },
  { source: 'person:甲', target: 'work:丙', label: '著有', evidence: '依据二' },
  { source: 'org:乙', target: 'work:丙', label: '收录于', evidence: '依据三' },
  { source: 'work:丙', target: 'time:2020', label: '发表日期', evidence: '依据四' },
]

console.log('组件渲染验证（SSR 实际执行）')
console.log('='.repeat(66))

await render('图谱：有数据', '/src/components/special/GraphCanvas.vue', { nodes, edges, focusNodeId: '' }, [
  'graph-shell',
  'class="canvas"',
  'graph-toolbar',
  '怎么用',
])

await render(
  '图谱：空数据（应说明原因而不是一片白）',
  '/src/components/special/GraphCanvas.vue',
  { nodes: [], edges: [], focusNodeId: '' },
  ['graph-shell', 'canvas-empty', '暂无关系数据'],
)

await render(
  '图谱：外部聚焦',
  '/src/components/special/GraphCanvas.vue',
  { nodes, edges, focusNodeId: 'person:甲' },
  ['graph-shell', 'class="canvas"'],
)

await render('详情抽展：关闭态', '/src/components/special/ItemDetailDrawer.vue', { itemId: null }, [])

// 打开态会去请求接口 —— Node 里取不到，走的是错误分支，
// 但**头部与关闭按钮在所有分支之外**，所以必须渲染出来。
// 遮罩类名取自弹窗外壳 `BaseModal`（`modal-overlay`）：抽展自己那层壳已删掉，
// 只剩 `#header` 插槽里的头部与关闭按钮。
await render(
  '详情抽展：打开态（接口不可用也应有头部与关闭按钮）',
  '/src/components/special/ItemDetailDrawer.vue',
  { itemId: 1 },
  ['modal-overlay', 'drawer-head', 'icon-btn'],
)

console.log('='.repeat(66))
// 档案页依赖 vue-router 的 useRoute/useRouter，装一个内存路由。
// 接口在 Node 里取不到，走的是错误分支 —— 但**页面骨架必须渲染出来**，
// 这正是「模板引用了不存在的变量就整块空白」那类 bug 的检测点。
await render(
  '学者档案页',
  '/src/views/ScholarProfileView.vue',
  {},
  ['profile-view', 'page-head'],
  async (app) => {
    const { createRouter, createMemoryHistory } = await server.ssrLoadModule('vue-router')
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', component: { template: '<div/>' } },
        { path: '/special', name: 'special', component: { template: '<div/>' } },
        {
          path: '/special/scholar/:id',
          name: 'scholar-profile',
          component: { template: '<div/>' },
        },
      ],
    })
    router.push('/special/scholar/1')
    await router.isReady()
    app.use(router)
  },
)

// 整个特藏页 —— 带着「有数据」的图谱渲染。
// 整个特藏页 —— 验证它的模板能渲染、不抛错。
//
// **注意这里验不到什么。** 数据是在 `onMounted` 里加载的，而 SSR 不执行
// `onMounted`，所以走的必然是「暂无关系数据」那条分支；「有数据时画布是否出现」
// 这个检查在 SSR 里做不到。曾经在这里断言过 `class="canvas"`，结果只是让检查
// 恒久失败，而不是真的在验证什么。
//
// 那条分支的真实缺陷（`<GraphCanvas v-else>` 被插入的元素偷走配对，导致有数据时
// 画布被隐藏）改成了结构上不可能出错的形式：用 `<template v-else>` 包住整个
// 「有数据」分支，GraphCanvas 上不再有 v-else。我也试过写静态检查去抓这类配对错误，
// 但它在真实代码里报出 52 处误报 —— 因为「两条相邻的 v-if 链，v-else 想闭哪一条」
// 在结构上无法区分，只在人的意图里。**报一堆误报的检查比没有检查更糟**，所以删了。
await render(
  '特藏页（模板可渲染）',
  '/src/views/SpecialCollectionView.vue',
  {},
  ['special-view', 'page-head', '特藏数字人文'],
  async (app) => {
    // **pinia / vue-router 必须用 Node 常规导入的那一份。**
    // `server.ssrLoadModule('pinia')` 会加载另一个模块实例，
    // `setActivePinia` 影响不到组件用的那份，于是报
    // `getActivePinia() was called but there was no active Pinia`。
    const pinia = createPinia()
    setActivePinia(pinia)
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', component: { template: '<div/>' } },
        { path: '/special', name: 'special', component: { template: '<div/>' } },
        {
          path: '/special/scholar/:id',
          name: 'scholar-profile',
          component: { template: '<div/>' },
        },
      ],
    })
    router.push('/special')
    await router.isReady()
    app.use(router)
    app.use(pinia)
  },
)

// 空间使用页的 AI 解读卡只属于管理员：学生端不应渲染 `ai-panel`。
// 这里同时覆盖「学生不显示」与「管理员显示」，避免把两组角色都测成同一个分支。
await render(
  '空间使用：学生不显示 AI 解读卡',
  '/src/views/SpaceView.vue',
  {},
  ['space-view'],
  await setupRole('student'),
  ['ai-panel'],
)

await render(
  '空间使用：管理员显示 AI 解读卡',
  '/src/views/SpaceView.vue',
  {},
  ['space-view', 'ai-panel'],
  await setupRole('admin'),
)

if (failed) {
  console.log(`  ${failed} 项失败 —— 模板引用了未定义的标识符时就是这样：构建通过、页面空白`)
  process.exitCode = 1
} else {
  console.log('  全部通过')
}

await server.close()
