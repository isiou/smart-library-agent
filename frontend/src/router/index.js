/**
 * 路由表与两个全局钩子。
 *
 * - `meta.requiresAuth` / `meta.requiresAdmin` 在 `beforeEach` 里把关，
 *   凭据从 `utils/session.js` 读（不直接碰 localStorage）；
 * - `meta.title` 在 `afterEach` 里写进 `document.title`：这是浏览器标签页的
 *   唯一来源，路由不设标题时退回应用名。
 *
 * 页面显示用的中文名与侧栏 / 顶栏保持一致（智能对话、图书检索、特藏数字人文……），
 * 同一个页面在两处叫不同名字会让人以为进错了地方。
 */
import { createRouter, createWebHistory } from 'vue-router'
import { getToken, getUser } from '../utils/session'

/** 无 `meta.title` 路由的兜底标题，与 index.html 里的 <title> 一致。 */
const APP_NAME = 'AI 图书馆智能系统'

const routes = [
  {
    // 登录实际走 `/chat?login=1`（LoginModal 由查询参数拉起），所以这条记录
    // 到不了任何页面。保留它是因为曾经的深链 `/login` 已被文档提及，
    // 直接删掉会让老链接落到 catch-all 上——行为一样，但少了一层说明。
    path: '/login',
    name: 'login',
    redirect: '/chat',
  },
  {
    path: '/',
    redirect: '/chat',
  },
  {
    path: '/chat',
    name: 'chat',
    component: () => import('../views/ChatView.vue'),
    meta: { title: '智能对话', fullBleed: true },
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
    meta: { title: '图书检索' },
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
    meta: { title: '规章查询' },
  },
  {
    path: '/admin',
    name: 'admin',
    component: () => import('../views/AdminDashboard.vue'),
    meta: { requiresAuth: true, requiresAdmin: true, title: '管理仪表盘' },
  },
  // ---- Tier 1.2 学习社群 / 兴趣图谱 ----
  {
    path: '/community',
    name: 'community',
    component: () => import('../views/CommunityView.vue'),
    meta: { requiresAuth: true, title: '学习社群' },
  },
  // ---- Tier 2.5 特藏数字人文（阅读面向所有读者，包括游客） ----
  // 学者档案做成独立路由而不是抽展：可以收藏、可以分享链接，
  // 也给「论文列表 + 关系 + 同机构学人」并排展示留出空间。
  {
    path: '/special/scholar/:id',
    name: 'scholar-profile',
    component: () => import('../views/ScholarProfileView.vue'),
    meta: { title: '学者档案' },
  },
  {
    path: '/special',
    name: 'special',
    component: () => import('../views/SpecialCollectionView.vue'),
    meta: { title: '特藏数字人文' },
  },
  // ---- Tier 2.7 馆藏管理智能体（管理员） ----
  {
    path: '/insights',
    name: 'insights',
    component: () => import('../views/InsightsView.vue'),
    meta: { requiresAuth: true, requiresAdmin: true, title: '馆藏分析' },
  },
  // ---- 空间维度（大赛四大维度之一；阅读面向所有登录读者） ----
  {
    path: '/space',
    name: 'space',
    component: () => import('../views/SpaceView.vue'),
    meta: { requiresAuth: true, title: '空间使用' },
  },
  // ---- 活动中心（学生可读、管理员可改，所以不加 requiresAdmin） ----
  {
    path: '/activities',
    name: 'activities',
    component: () => import('../views/ActivityCenterView.vue'),
    meta: { requiresAuth: true, title: '活动中心' },
  },
  // 纯重定向记录（`/`、`/login`、catch-all）不设 meta.title：
  // 它们不会真正渲染页面，标签页标题交给重定向后的目标。
  {
    path: '/:pathMatch(.*)*',
    redirect: '/chat',
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach((to, from, next) => {
  const isAuthenticated = !!getToken()
  const user = getUser()

  if (to.meta.requiresAuth && !isAuthenticated) {
    return next('/chat?login=1')
  }
  if (to.meta.requiresAdmin && user?.role !== 'admin') {
    return next('/chat')
  }
  next()
})

router.afterEach((to) => {
  document.title = typeof to.meta.title === 'string' && to.meta.title ? to.meta.title : APP_NAME
})

export default router
