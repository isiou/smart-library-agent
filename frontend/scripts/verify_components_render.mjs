// 用 SSR 渲染组件，校验模板绑定与 Teleport 内容

import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import path from 'node:path'
import { createServer } from 'vite'

// 在 Node 环境提供 localStorage 最小实现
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
const ADMIN_STUB = path.resolve('scripts/stubs/adminApi.mjs')
const CHAT_STUB = path.resolve('scripts/stubs/chatApi.mjs')

const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
  resolve: {
    alias: [
      // 将真实 API 模块替换为 SSR 打桩实现
      { find: /^.*\/api\/specialCollection$/, replacement: STUB },
      // 管理端 API 打桩：导出面与 `src/api/admin.js` 一致
      { find: /^.*\/api\/admin$/, replacement: ADMIN_STUB },
      // 对话 API 打桩：导出面与 `src/api/chat.js` 一致
      { find: /^.*\/api\/chat$/, replacement: CHAT_STUB },
    ],
  },
})

// 从 Vite SSR 模块图加载 Pinia 安装器
const { installPinia } = await server.ssrLoadModule('/scripts/stubs/piniaSetup.mjs')

let failed = 0

/**
 * 渲染信息
 *
 * @param label 参数值
 * @param modulePath 参数值
 * @param props 参数值
 * @param expect 参数值
 * @param setup 参数值
 * @param forbid 参数值
 * @param counts 参数值
 */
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
    // 为页面提供内存路由实例
    if (setup) await setup(app)
    // 从 SSR 上下文的 teleports 读取弹窗内容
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

  // Vue 把渲染错误记在 errors 里，没抛出但也没渲染出内容同样算失败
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

/** setup角色信息 */
async function setupRole(role) {
  return async (app) => {
    installPinia(app)
    const { useAuthStore } = await server.ssrLoadModule('/src/stores/auth.js')
    useAuthStore().user = { role, username: role }
  }
}

// 书目卡片用 useRouter 做 SPA 跳转，SSR 下也必须装一个内存路由
/**
 * setupRouter信息
 *
 * @param app 参数值
 */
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
  // 返回入口必须贴在画布上，不能只放在会被聚焦摘要顶出视口的工具栏里
  ['graph-shell', 'class="canvas"', 'canvas-back', '返回全图'],
)

await render(
  '图谱：关键词聚焦',
  '/src/components/special/GraphCanvas.vue',
  {
    nodes: [...nodes, { id: 'keyword:嘉庚', kind: 'keyword', degree: 1 }],
    edges: [...edges, { source: 'keyword:嘉庚', target: 'person:甲', label: '关联资料' }],
    pinNodeId: 'keyword:嘉庚',
  },
  // 关键词视图同样要有画布内返回入口，且页眉说明当前是关键词聚焦
  ['canvas-back', '关键词：', '#嘉庚'],
)

// 对话正文的引用角标，`[参考 N]` 必须变成回指来源面板的上标
await render(
  '对话正文：引用角标',
  '/src/components/chat/MarkdownContent.vue',
  { text: '开放时间 07:00–23:00 [参考 1][参考 2]', citations: true },
  ['md-cite', 'href="#src-1"', 'href="#src-2"'],
)

// 校验链接形式的引用角标渲染为上标
await render(
  '对话正文：链接化的角标',
  '/src/components/chat/MarkdownContent.vue',
  { text: '[参考 3](https://library.xujc.com/a/page.htm)', citations: true },
  ['md-cite', 'href="#src-3"'],
  null,
  ['library.xujc.com'],
)

// 校验角标只替换 text token
await render(
  '对话正文：链接属性里的引用文本保持原样',
  '/src/components/chat/MarkdownContent.vue',
  { text: '[链接](https://example.com "见 [参考 2]")', citations: true },
  ['title="见 [参考 2]"', 'href="https://example.com"'],
  null,
  ['md-cite'],
)

// 校验无来源时剥离引用角标
await render(
  '对话正文：没有来源时不渲染角标',
  '/src/components/chat/MarkdownContent.vue',
  { text: '馆藏位置在三楼 [参考 1]', citations: true, citationCount: 0 },
  ['馆藏位置在三楼'],
  null,
  ['md-cite', '参考 1'],
)

// 有来源但编号越界时同样剥离，只保留 sources 中存在的编号
await render(
  '对话正文：越界角标被剥离',
  '/src/components/chat/MarkdownContent.vue',
  { text: '事实一 [参考 1]，事实二 [参考 3]', citations: true, citationCount: 2 },
  ['md-cite', 'href="#src-1"', '事实二'],
  null,
  ['href="#src-3"', '参考 3'],
  [{ probe: 'md-cite', count: 1 }],
)

// 对话书目卡片在卡片内渲染推荐反馈与馆藏复本，字段来自工具发布的 cards，组件只负责展示而不从正文解析书名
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
  // 校验推荐反馈按钮仅出现在推荐卡片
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

const svgCards = [
  {
    kind: 'svg',
    mode: 'preview',
    items: [
      {
        title: '借阅示意',
        svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50"><text>借书</text></svg>',
      },
    ],
  },
]

await render(
  '对话 SVG：历史卡片以图片渲染',
  '/src/components/chat/ChatBubble.vue',
  { message: { role: 'assistant', content: '这是借阅示意。', cards: svgCards } },
  ['svg-preview-card', 'alt="借阅示意"', 'src="data:image/svg+xml;charset=utf-8,%3Csvg'],
  installPinia,
  ['<text>借书</text>'],
)

await render(
  '对话 SVG：流式期间不显示图示',
  '/src/components/chat/ChatBubble.vue',
  { message: { role: 'assistant', content: '' }, isStreaming: true, streamCards: svgCards },
  [],
  installPinia,
  ['svg-preview-card', 'data:image/svg+xml'],
)

// 交互表单：模型只提供 schema，组件负责可操作态、必填控件与提交文案
const choiceCard = {
  id: 'form-demo',
  title: '图书馆建模需求',
  description: '请选择使用场景',
  questions: [
    {
      id: 'scene',
      label: '使用场景',
      type: 'single',
      required: true,
      options: [
        { value: 'book', label: '图书定位' },
        { value: 'nav', label: '室内导航' },
      ],
    },
  ],
  submit_label: '提交建模需求',
  submit_prefix: '请据此继续完善模型和定位数据。',
}
await render(
  '对话选择表单：可操作态',
  '/src/components/chat/ChoiceFormCard.vue',
  { card: choiceCard, active: true },
  ['choice-form', '图书馆建模需求', '使用场景', '图书定位', '提交建模需求', 'type="radio"'],
)
await render(
  '对话选择表单：历史禁用态',
  '/src/components/chat/ChoiceFormCard.vue',
  { card: choiceCard, active: false },
  ['choice-form', '这条表单已提交或会话已继续'],
  null,
  ['提交建模需求'],
)

await render(
  '流程图：SSR 保留源码与容器',
  '/src/components/chat/MermaidDiagram.vue',
  { code: 'graph TD\n  A[咨询] --> B[查看详情]' },
  ['mermaid-figure', '查看图表源码', 'graph TD', 'B[查看详情]'],
)

await render(
  '网页图片卡片：缩略图、说明与来源',
  '/src/components/chat/WebImageCards.vue',
  {
    cards: [
      {
        kind: 'web_images',
        mode: 'page',
        items: [
          {
            id: 'a'.repeat(64),
            path: `/api/v1/chat/web-images/${'a'.repeat(64)}`,
            alt: '图书馆中庭',
            source_url: 'https://example.com/library',
          },
        ],
      },
    ],
  },
  ['web-images', '图书馆中庭', '原网页', '查看图片：图书馆中庭'],
)

// 过程时间线展开态要渲染工具步骤，折叠动画的钩子不能破坏 SSR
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

// 多轮推荐会合并出十几本，推荐与检索走横向书架，全部条目都在轨道里并可左右滑动或箭头浏览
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
  ['候选项9', 'book-carousel-nav', 'aria-label="向后浏览书目"'],
  setupRouter,
  ['展开其余'],
)

// 在线检索列表不返回复本，卡片先显示查询占位再由 onMounted 按 marc_no 查馆藏，SSR 不执行 onMounted 所以这里验证占位与模板绑定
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

// 校验弹窗头部与关闭按钮各出现一次
await render(
  '弹窗外壳：标题与关闭按钮只出现一次',
  '/src/components/common/ModalShell.vue',
  { show: true, title: '弹窗标题回归测试' },
  ['modal-shell-head', 'modal-shell-close'],
  null,
  [],
  [
    // 标题还会出现在面板的 aria-label 上，这里只数元素正文
    { probe: '>弹窗标题回归测试<', count: 1 },
    { probe: 'aria-label="关闭"', count: 1 },
  ],
)

// 校验兴趣分析面板的图表容器与指标渲染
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

// 打开态会请求端点但 Node 里取不到并走错误分支，头部与关闭按钮在所有分支之外所以必须渲染出来 遮罩类名取自弹窗外壳 `BaseModal` 的 `modal-overlay`，抽展只剩 `#header` 插槽里的头部与关闭按钮
await render(
  '详情抽展：打开态（接口不可用也应有头部与关闭按钮）',
  '/src/components/special/ItemDetailDrawer.vue',
  { itemId: 1 },
  ['modal-overlay', 'drawer-head', 'icon-btn'],
)

console.log('='.repeat(66))
// 档案页依赖 vue-router 的 useRoute/useRouter，装一个内存路由，端点数据取不到会走错误分支但页面骨架必须渲染出来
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
    // 展项抽屉的 `isAdmin` 读取 auth store，必须先装好 Pinia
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

// 校验特藏页模板可渲染且 v-else 配对正确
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

// 校验 AI 解读卡对学生隐藏、对管理员显示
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

// 校验管理仪表盘骨架与页签的 SSR 渲染
await render('管理仪表盘（模板可渲染）', '/src/views/AdminDashboardView.vue', {}, [
  'admin-page',
  '管理仪表盘',
  'admin-tabs',
  '概览',
  '图书管理',
  '用户管理',
  '借阅管理',
])

// 对话页：1172 行 SFC + 会话侧栏 + 输入区 + 人格条 + 两个确认框，store 依赖最重
await render(
  '对话页（模板可渲染）',
  '/src/views/ChatView.vue',
  {},
  ['chat-page', 'chat-main', 'session-title', '智能问答', '馆员', '输入问题或检索需求'],
  async (app) => {
    installPinia(app)
    const { createRouter, createMemoryHistory } = await server.ssrLoadModule('vue-router')
    const router = createRouter({
      history: createMemoryHistory(),
      routes: [
        { path: '/chat', name: 'chat', component: { template: '<div/>' } },
        { path: '/memory', name: 'memory', component: { template: '<div/>' } },
      ],
    })
    router.push('/chat')
    await router.isReady()
    app.use(router)
  },
)

if (failed) {
  console.log(`  ${failed} 项失败 —— 模板引用了未定义的标识符时就是这样：构建通过、页面空白`)
  process.exitCode = 1
} else {
  console.log('  全部通过')
}

await server.close()
