import { createRouter, createWebHistory } from 'vue-router'

const routes = [
  {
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
    meta: { requiresAuth: true, requiresAdmin: true },
  },
  {
    path: '/books',
    name: 'books',
    component: () => import('../views/BookSearchView.vue'),
  },
  {
    path: '/borrowing',
    name: 'borrowing',
    component: () => import('../views/BorrowingView.vue'),
    meta: { requiresAuth: true },
  },
  {
    path: '/regulations',
    name: 'regulations',
    component: () => import('../views/RegulationView.vue'),
  },
  {
    path: '/admin',
    name: 'admin',
    component: () => import('../views/AdminDashboard.vue'),
    meta: { requiresAuth: true, requiresAdmin: true },
  },
  // ---- Tier 1.2 学习社群 / 兴趣图谱 ----
  {
    path: '/community',
    name: 'community',
    component: () => import('../views/CommunityView.vue'),
    meta: { requiresAuth: true },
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
  },
  // ---- Tier 2.7 馆藏管理智能体（管理员） ----
  {
    path: '/insights',
    name: 'insights',
    component: () => import('../views/InsightsView.vue'),
    meta: { requiresAuth: true, requiresAdmin: true },
  },
  // ---- 空间维度（大赛四大维度之一；阅读面向所有登录读者） ----
  {
    path: '/space',
    name: 'space',
    component: () => import('../views/SpaceView.vue'),
    meta: { requiresAuth: true },
  },
  // ---- 活动中心（学生可读、管理员可改，所以不加 requiresAdmin） ----
  {
    path: '/activities',
    name: 'activities',
    component: () => import('../views/ActivityCenterView.vue'),
    meta: { requiresAuth: true },
  },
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
  const token = localStorage.getItem('auth_token')
  let user = null
  try {
    user = JSON.parse(localStorage.getItem('auth_user') || 'null')
  } catch {
    user = null
  }
  const isAuthenticated = !!token

  if (to.meta.requiresAuth && !isAuthenticated) {
    return next('/chat?login=1')
  }
  if (to.meta.requiresAdmin && user?.role !== 'admin') {
    return next('/chat')
  }
  next()
})

export default router
