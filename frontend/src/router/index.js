/** 路由表与两个全局钩子 */
import { createRouter, createWebHistory } from 'vue-router'
import { getToken, getUser } from '../utils/session'
import { reportFatalError } from '../utils/appError'
import { scrollBehavior as motionSafeScroll } from '../utils/motion'
import { isQueryOnlyChange } from '../utils/navigation'

/** 无 `meta.title` 路由的兜底标题，与 index.html 里的 <title> 一致 */
const APP_NAME = 'AI 图书馆智能系统'

const routes = [
  {
    // 登录实际走 `/chat?login=1`（`LoginModal` 由查询参数拉起），所以这条记录 到不了任何页面
    path: '/login',
    name: 'login',
    redirect: '/chat',
  },
  {
    path: '/',
    redirect: '/chat',
  },
  {
    // 对话页：`/chat` 是新对话入口，`/chat/<session_id>` 是会话详情
    path: '/chat/:sessionId?',
    name: 'chat',
    component: () => import('../views/ChatView.vue'),
    meta: { title: '智能问答', fullBleed: true },
    beforeEnter: (to) => {
      const sessionId = String(to.params.sessionId || '')
      // 与后端 `_VALID_SESSION_ID` 保持一致；畸形 id 直接回到新对话，不发请求
      return !sessionId || /^[A-Za-z0-9_-]{8,64}$/.test(sessionId) ? true : { name: 'chat', query: to.query }
    },
  },
  {
    path: '/latest-news',
    name: 'latest-news',
    component: () => import('../views/LatestNewsView.vue'),
    meta: { title: '最新消息' },
  },
  {
    path: '/sources/:collection/:id',
    name: 'source-detail',
    component: () => import('../views/SourceDetailView.vue'),
    meta: { title: '来源详情' },
  },
  {
    path: '/knowledge',
    name: 'knowledge',
    component: () => import('../views/KnowledgeManageView.vue'),
    meta: { requiresAuth: true, requiresAdmin: true, title: '知识库' },
  },
  {
    path: '/books',
    name: 'books',
    component: () => import('../views/BookSearchView.vue'),
    meta: { title: '馆藏检索', fullBleed: true },
  },
  {
    // 对话书目卡片进入的详情页
    path: '/books/detail/:id',
    name: 'book-detail',
    component: () => import('../views/BookDetailView.vue'),
    meta: { title: '书目详情' },
  },
  {
    path: '/borrowing',
    name: 'borrowing',
    component: () => import('../views/BorrowingView.vue'),
    meta: { requiresAuth: true, title: '借阅记录' },
  },
  {
    path: '/memory',
    name: 'memory',
    component: () => import('../views/MemoryView.vue'),
    meta: { requiresAuth: true, title: '长期记忆' },
  },
  {
    path: '/regulations',
    name: 'regulations',
    component: () => import('../views/RegulationView.vue'),
    meta: { title: '规章制度' },
  },
  {
    path: '/admin/sync',
    name: 'admin-sync',
    component: () => import('../views/AdminSyncView.vue'),
    meta: { requiresAuth: true, requiresAdmin: true, title: '同步管理' },
  },
  {
    path: '/admin/indexes',
    name: 'admin-indexes',
    component: () => import('../views/IndexManageView.vue'),
    meta: { requiresAuth: true, requiresAdmin: true, title: '索引管理' },
  },
  {
    path: '/admin',
    name: 'admin',
    component: () => import('../views/AdminDashboardView.vue'),
    meta: { requiresAuth: true, requiresAdmin: true, title: '管理仪表盘' },
  },

  // Tier 1.2 学习社群 / 兴趣图谱
  {
    path: '/community',
    name: 'community',
    component: () => import('../views/CommunityView.vue'),
    meta: { requiresAuth: true, title: '学习社群与兴趣图谱' },
  },
  // Tier 2.5 特藏数字人文（阅读面向所有读者，包括游客） 学者档案做成独立路由而不是抽展：可以收藏、可以分享链接， 也给「论文列表 + 关系 + 同机构学人」并排展示留出空间
  {
    path: '/special/exhibition/:id',
    name: 'exhibition',
    component: () => import('../views/ExhibitionView.vue'),
    // 独立展览页与特藏展厅同属一个沉浸式模块，不套应用侧栏
    meta: { title: '线上策展', standalone: true },
  },
  {
    path: '/special/scholar/:id',
    name: 'scholar-profile',
    component: () => import('../views/ScholarProfileView.vue'),
    // 学人档案是特藏展厅的延伸：与 `/special`、`/special/exhibition/:id` 同一套沉浸式外壳，不套应用侧栏
    meta: { title: '学人档案', standalone: true },
  },
  {
    path: '/special',
    name: 'special',
    component: () => import('../views/SpecialCollectionView.vue'),
    // 全屏独立展厅：离开应用侧栏/顶栏，页内保留「返回图书馆」入口
    meta: { title: '特藏数字人文', standalone: true },
  },
  // Tier 2.7 馆藏分析（管理员）
  {
    path: '/insights',
    name: 'insights',
    component: () => import('../views/InsightsView.vue'),
    meta: { requiresAuth: true, requiresAdmin: true, title: '馆藏分析' },
  },
  // 馆藏布局：四层平面 + 索书号定位
  {
    path: '/layout',
    name: 'layout',
    component: () => import('../views/LibraryLayoutView.vue'),
    meta: { title: '馆藏布局' },
  },
  // 空间使用分析（大赛四大维度之一；阅读面向所有登录读者）
  {
    path: '/space',
    name: 'space',
    component: () => import('../views/SpaceView.vue'),
    meta: { requiresAuth: true, title: '空间使用分析' },
  },
  // 活动中心（阅读档案公开；排期活动与报名在页面内要求登录）
  {
    path: '/activities',
    name: 'activities',
    component: () => import('../views/ActivityCenterView.vue'),
    meta: { title: '活动中心' },
  },
  {
    // 保留阅读活动档案旧地址，避免历史链接落到 catch-all
    path: '/reading-activities',
    redirect: (to) => ({ name: 'activities', query: { ...to.query, tab: 'reading' } }),
  },
  // 纯重定向记录（`/`、`/login`、catch-all）不设 meta.title： 它们不会真正渲染页面，标签页标题交给重定向后的目标
  {
    path: '/:pathMatch(.*)*',
    redirect: '/chat',
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
  /** 滚动Behavior信息 */
  scrollBehavior(to, from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash, behavior: motionSafeScroll() }
    // 查询串承载图谱聚焦、筛选与分页等页面状态；同页只改查询时保持视口， 否则一次节点点击就会把读者从图谱甩回页首
    if (isQueryOnlyChange(to, from)) return false
    return { top: 0 }
  },
})

router.beforeEach((to, from, next) => {
  const isAuthenticated = !!getToken()
  const user = getUser()

  if (to.meta.requiresAuth && !isAuthenticated) {
    // 记录登录前的目标路由；登录成功后回到该路由，而不是落在对话页
    const query = { login: '1', reason: 'required' }
    if (to.path !== '/chat') query.redirect = to.fullPath
    return next({ path: '/chat', query })
  }
  if (to.meta.requiresAdmin && user?.role !== 'admin') {
    // 静默弹回会让用户以为点错了：留一条一次性提示，ChatView 挂载时读取并清除
    try {
      sessionStorage.setItem('admin_denied_notice', '1')
    } catch {
      // sessionStorage 不可用时退回旧行为（静默弹回）
    }
    // 从 /chat 本身点管理入口时不会重新挂载 ChatView，需要事件即时提示
    if (typeof window !== 'undefined') window.dispatchEvent(new Event('admin-denied'))
    return next('/chat')
  }
  next()
})

router.afterEach((to) => {
  document.title = typeof to.meta.title === 'string' && to.meta.title ? to.meta.title : APP_NAME
})

router.onError((error) => {
  console.error('Router error:', error)
  // 发版后旧页面继续按旧 chunk 地址取模块会 404；给用户一个可重试的兜底页， 而不是点了导航毫无反应
  if (
    /dynamically imported module|Loading chunk|Importing a module script failed/i.test(String(error?.message))
  ) {
    reportFatalError('页面资源已更新或加载失败，请刷新后重试')
  }
})

export default router
