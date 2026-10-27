/**
 * 用 SSR 真正执行组件，抓出「构建能过、运行时才炸」的错误。
 *
 * 为什么需要它
 *
 * 模板里引用一个脚本中不存在的标识符时：构建照样通过，Vue 只在运行时往控制台
 * 打一行警告，页面上那块直接变空白。
 * 回归绊线：`GraphCanvas` 把 `layoutStats` 改名成 `overlapsRemaining` 时模板漏改一处，
 * 整个图谱区域渲染成空，而 `npm run build` 与后端静态检查都是绿的。
 *
 * 它同时解释了另外两个看似无关的症状：子组件渲染抛错会中断父组件的 patch，
 * 于是「切到图谱 tab 没反应」「详情抽展的关闭按钮没反应」都一起出现了。
 * 一个渲染错误可以让三个不相干的功能同时看起来坏掉。
 *
 * Teleport 的内容不在主 HTML 里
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
      // 不打桩的话真实请求在 Node 里必然失败，走到的是空状态分支 ——
      // 而那个分支恰恰掩盖了要测的 bug。
      // 必须匹配整个说明符。只匹配尾部的话 Vite 会保留相对前缀，
      // 解析出 `../../api/D:/...` 这种畸形路径。
      { find: /^.*\/api\/specialCollection$/, replacement: STUB },
    ],
  },
})

// Pinia 必须从 Vite 的 SSR 模块图里加载：直接 `import` 拿到的是 Node 的另一份
// 实例，与组件里的 store 不是同一个模块，`setActivePinia()` 因而不起作用。
const { installPinia } = await server.ssrLoadModule('/scripts/stubs/piniaSetup.mjs')

let failed = 0

async function render(label, modulePath, props, expect, setup, forbid = [], counts = []) {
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
    // Teleport 的内容不在主 HTML 里。 弹窗外壳（`BaseModal`）统一 Teleport 到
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
  const countOf = (probe) => html.split(probe).length - 1
  const wrongCounts = counts.filter(({ probe, count }) => countOf(probe) !== count)

  if (vueErrors.length || missing.length || present.length || wrongCounts.length) {
    failed += 1
    console.log(`  FAIL ${label}（${name}）`)
    for (const e of vueErrors) console.log(`       ${e.slice(0, 160)}`)
    for (const m of missing) console.log(`       缺少预期内容: ${m}`)
    for (const p of present) console.log(`       不应出现的内容: ${p}`)
    for (const { probe, count } of wrongCounts) {
      console.log(`       数量不符: ${probe}（期望 ${count}，实际 ${countOf(probe)}）`)
    }
    return
  }

  console.log(`  OK   ${label}（${name}，${html.length} 字符）`)
}

async function setupRole(role) {
  return async (app) => {
    installPinia(app)
    const { useAuthStore } = await server.ssrLoadModule('/src/stores/auth.js')
    useAuthStore().user = { role, username: role }
  }
}

// 书目卡片用 useRouter 做 SPA 跳转，SSR 下也必须装一个内存路由。
async function setupRouter(app) {
  const { createRouter, createMemoryHistory } = await server.ssrLoadModule('vue-router')
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/', component: { template: '<div/>' } },
      { path: '/chat', component: { template: '<div/>' } },
      { path: '/books', component: { template: '<div/>' } },
      { path: '/books/detail/:id', component: { template: '<div/>' } },
    ],
  })
  router.push('/chat')
  await router.isReady()
  app.use(router)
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
  '操作说明',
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

// 对话正文的引用角标：`[参考 N]` 必须变成回指来源面板的上标。
await render(
  '对话正文：引用角标',
  '/src/components/chat/MarkdownContent.vue',
  { text: '开放时间 07:00–23:00 [参考 1][参考 2]', citations: true },
  ['md-cite', 'href="#src-1"', 'href="#src-2"'],
)

// 回归绊线：模型把角标写成 Markdown 链接文字（`[参考 3](URL)`）时，
// markdown-it 会把它渲染成普通锚文本，正文里就看不到角标了。
await render(
  '对话正文：链接化的角标',
  '/src/components/chat/MarkdownContent.vue',
  { text: '[参考 3](https://library.xujc.com/a/page.htm)', citations: true },
  ['md-cite', 'href="#src-3"'],
  null,
  ['library.xujc.com'],
)

// 回归绊线：角标替换若发生在已渲染的 HTML 上，链接 title 里的 `[参考 2]` 也会被
// 换成带引号的 `<sup>`，提前闭合属性并破坏 v-html 结构。角标必须只在 text token 上处理。
await render(
  '对话正文：链接属性里的引用文本保持原样',
  '/src/components/chat/MarkdownContent.vue',
  { text: '[链接](https://example.com "见 [参考 2]")', citations: true },
  ['title="见 [参考 2]"', 'href="https://example.com"'],
  null,
  ['md-cite'],
)

// 回归绊线：没有 sources 的回合（书目/架位工具）模型仍可能写 [参考 1]；
// 没有可指向的来源时必须剥离，不能留下悬空角标。
await render(
  '对话正文：没有来源时不渲染角标',
  '/src/components/chat/MarkdownContent.vue',
  { text: '馆藏位置在三楼 [参考 1]', citations: true, citationCount: 0 },
  ['馆藏位置在三楼'],
  null,
  ['md-cite', '参考 1'],
)

// 有来源但编号越界时同样剥离，只保留 sources 中存在的编号。
await render(
  '对话正文：越界角标被剥离',
  '/src/components/chat/MarkdownContent.vue',
  { text: '事实一 [参考 1]，事实二 [参考 3]', citations: true, citationCount: 2 },
  ['md-cite', 'href="#src-1"', '事实二'],
  null,
  ['href="#src-3"', '参考 3'],
  [{ probe: 'md-cite', count: 1 }],
)

// 对话书目卡片：推荐条目的反馈按钮与馆藏复本都在卡片内渲染。
// 字段来自工具发布的 cards，组件只负责展示，不再从正文解析书名。
const bookCards = [
  {
    kind: 'books',
    mode: 'recommend',
    featured_count: 2,
    items: [
      {
        book_id: 1,
        marc_no: 'M1',
        title: '三体',
        author: '刘慈欣',
        category: 'fiction',
        call_no: 'I247.5/1',
        year: null,
        publisher: null,
        status: '可借',
        location: null,
        source: 'db',
        holdings: [],
        holdings_total: 0,
      },
    ],
  },
  {
    kind: 'books',
    mode: 'location',
    items: [
      {
        book_id: 2,
        marc_no: 'M2',
        title: '活着',
        author: '余华',
        category: 'fiction',
        call_no: 'I247.5/2',
        year: null,
        publisher: null,
        status: null,
        location: null,
        source: 'opac',
        holdings: [
          {
            location: '嘉庚中文书库',
            shelf: '三楼12架',
            status: '已借出',
            call_no: 'I247.5/2',
            barcode: 'JG001',
          },
        ],
        holdings_total: 3,
      },
    ],
  },
  {
    kind: 'books',
    mode: 'search',
    items: [
      {
        book_id: 3,
        marc_no: 'M3',
        title: '检索到的书',
        author: '检索作者',
        category: 'technology',
        call_no: 'TP3/1',
        year: '2024',
        publisher: '测试出版社',
        status: '可借',
        location: '三楼书库',
        source: 'db',
        holdings: [],
        holdings_total: 0,
      },
    ],
  },
]
await render(
  '对话书目卡片：推荐反馈、检索结果与馆藏复本',
  '/src/components/chat/BookResultCards.vue',
  { cards: bookCards },
  [
    'book-results',
    '候选书目',
    '正文推荐已置顶',
    '馆藏位置',
    '检索结果',
    '三体',
    '检索到的书',
    '三楼书库',
    '1 条',
    '感兴趣',
    '不感兴趣',
    '嘉庚中文书库 三楼12架',
    '另有 2 条复本',
    'href="/books/detail/1?source=db',
    'href="/books/detail/M2?source=opac',
    'href="/books/detail/3?source=db',
  ],
  setupRouter,
  // 反馈只属于推荐；检索结果与馆藏位置都不渲染反馈按钮。
  // 推荐条目的反馈不能再按序号常显，否则前几本会与其余候选行为不一致。
  ['show-feedback'],
  [{ probe: '不感兴趣', count: 1 }],
)

await render(
  '对话书目卡片：没有数据时不占位',
  '/src/components/chat/BookResultCards.vue',
  { cards: [] },
  [],
  setupRouter,
  ['book-results'],
)

// 过程时间线：展开态要渲染工具步骤；折叠动画的钩子不能破坏 SSR。
await render(
  '对话过程：展开的工具步骤',
  '/src/components/chat/ChatProcess.vue',
  {
    steps: [
      {
        type: 'tool',
        call: { tool: 'recommend_books', status: 'done', summary: '找到 8 条结果' },
      },
    ],
    active: true,
  },
  ['正在检索资料', '筛选推荐图书', '找到 8 条结果'],
)

// 多轮推荐会合并出十几本；推荐/检索改成横向书架，全部条目都在轨道里，
// 通过左右滑动/箭头浏览，不再纵向展开。
const manyCards = [
  {
    kind: 'books',
    mode: 'recommend',
    items: Array.from({ length: 9 }, (_, index) => ({
      book_id: index + 1,
      marc_no: `M${index + 1}`,
      title: `候选项${index + 1}`,
      author: '作者',
      category: null,
      call_no: `TP${index + 1}/1`,
      year: null,
      publisher: null,
      status: null,
      location: null,
      source: 'db',
      holdings: [],
      holdings_total: 0,
    })),
  },
]
await render(
  '对话书目卡片：横向书架展示全部候选',
  '/src/components/chat/BookResultCards.vue',
  { cards: manyCards },
  ['左右拖动', '候选项9', 'book-carousel-nav', 'aria-label="向后浏览书目"'],
  setupRouter,
  ['展开其余'],
)

// 在线检索列表不返回复本，卡片先显示查询占位；onMounted 再按 marc_no 查馆藏
// （SSR 不执行 onMounted，因此这里验证占位与模板绑定）。
await render(
  '对话书目卡片：在线馆藏查询占位',
  '/src/components/chat/BookResultCards.vue',
  {
    cards: [
      {
        kind: 'books',
        mode: 'search',
        items: [
          {
            book_id: null,
            marc_no: '0004661997',
            title: '在线馆藏测试书',
            author: '在线作者',
            category: null,
            call_no: 'TP18/1',
            year: '2025',
            publisher: '在线出版社',
            status: null,
            location: null,
            source: 'opac',
            holdings: [],
            holdings_total: 0,
          },
        ],
      },
    ],
  },
  ['在线馆藏测试书', '馆藏…', '在线出版社', 'TP18/1'],
  setupRouter,
)

// 回归绊线：ModalShell 自己渲染固定头部，若仍让 BaseModal 渲染默认头部，
// 标题与关闭按钮会各出现两次（管理端编辑图书 / 用户、活动详情都出现过）。
await render(
  '弹窗外壳：标题与关闭按钮只出现一次',
  '/src/components/common/ModalShell.vue',
  { show: true, title: '弹窗标题回归测试' },
  ['modal-shell-head', 'modal-shell-close'],
  null,
  [],
  [
    // 标题还会出现在面板的 aria-label 上，这里只数元素正文。
    { probe: '>弹窗标题回归测试<', count: 1 },
    { probe: 'aria-label="关闭"', count: 1 },
  ],
)

// 兴趣分析面板：SSR 不执行 onMounted，因此 ECharts 不会被导入；
// 这里验证图表容器、指标与关系图外壳都能渲染，避免模板绑定再次静默失效。
const interestGraph = {
  nodes: [
    { id: 'u1', kind: 'reader', label: '读者甲', department: '信息学院', community: '科幻', size: 2 },
    { id: 'u2', kind: 'reader', label: '读者乙', department: '法学院', size: 1 },
    { id: 't:科幻', kind: 'theme', label: '科幻', size: 2 },
    { id: 't:历史', kind: 'theme', label: '历史', size: 1 },
  ],
  edges: [
    { source: 'u1', target: 't:科幻', kind: 'interest' },
    { source: 'u1', target: 't:历史', kind: 'interest' },
    { source: 'u2', target: 't:科幻', kind: 'interest' },
    { source: 'u1', target: 'u2', kind: 'peer', weight: 0.8 },
  ],
  communities: [
    {
      name: '科幻研读社',
      theme: '科幻',
      member_count: 2,
      members: [
        { user_id: 1, display_name: '读者甲', affinity: 1 },
        { user_id: 2, display_name: '读者乙', affinity: 0.8 },
      ],
    },
  ],
}
await render(
  '兴趣分析面板：图表外壳与指标',
  '/src/components/community/InterestGraphPanel.vue',
  { graph: interestGraph },
  ['interest-analytics', 'theme-chart', 'heat-chart', 'network-chart', '读者与主题关系'],
)

await render('详情抽展：关闭态', '/src/components/special/ItemDetailDrawer.vue', { itemId: null }, [])

// 打开态会去请求端点 —— Node 里取不到，走的是错误分支，
// 但头部与关闭按钮在所有分支之外，所以必须渲染出来。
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
// 端点数据在 Node 里取不到，走的是错误分支 —— 但页面骨架必须渲染出来，
// 这正是「模板引用了不存在的变量就整块空白」那类 bug 的检测点。
await render(
  '学人档案页',
  '/src/views/ScholarProfileView.vue',
  {},
  ['scholar-page', 'sch-top'],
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

await render(
  '线上展览页（加载态）',
  '/src/views/ExhibitionView.vue',
  {},
  ['exhibition-page', '正在载入展览'],
  async (app) => {
    // 展项抽屉的 `isAdmin` 读取 auth store，必须先装好 Pinia。
    installPinia(app)
    const { createRouter, createMemoryHistory } = await server.ssrLoadModule('vue-router')
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/', component: { template: '<div/>' } },
        { path: '/special', name: 'special', component: { template: '<div/>' } },
        {
          path: '/special/exhibition/:id',
          name: 'exhibition',
          component: { template: '<div/>' },
        },
      ],
    })
    router.push('/special/exhibition/1')
    await router.isReady()
    app.use(router)
  },
)

// 特藏页 —— 验证它的模板能渲染、不抛错。
//
// 注意这里验不到什么。数据是在 `onMounted` 里加载的，而 SSR 不执行
// `onMounted`，所以走的必然是「暂无关系数据」那条分支；「有数据时画布是否出现」
// 在 SSR 里做不到，所以不要在这里断言 `class="canvas"` —— 那只会让检查恒久失败，
// 而不是真的在验证什么。
//
// 「有数据」分支的 v-else 配对要用 `<template v-else>` 包住整块，被插入的元素
// （如 `<GraphCanvas>`）才不会偷走配对。这类配对错误不要指望静态检查：
// 「两条相邻的 v-if 链，v-else 想闭哪一条」在结构上无法区分，只在人的意图里，
// 据此写的检查会在真实代码里报出一堆误报 —— 报一堆误报的检查比没有检查更糟。
await render(
  '特藏页（模板可渲染）',
  '/src/views/SpecialCollectionView.vue',
  {},
  ['special-view', 'page-head', '特藏数字人文'],
  async (app) => {
    installPinia(app)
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
    router.push('/special')
    await router.isReady()
    app.use(router)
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
