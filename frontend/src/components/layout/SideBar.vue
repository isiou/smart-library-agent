<script>
/**
 * 模块级状态：独立展厅会卸载侧栏，返回对话页时要据此选默认面板。
 * 放在普通 `<script>` 块而不是 `<script setup>`，因为后者每个实例都会跑一遍。
 */
const DH_ROUTE_NAMES = ['special', 'exhibition', 'scholar-profile']
let lastRouteName = null
</script>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import AppIcon from '../common/AppIcon.vue'
import LoginModal from '../common/LoginModal.vue'
import ThemeToggle from '../common/ThemeToggle.vue'
import AccountPanel from './AccountPanel.vue'
import ChatSessionList from '../chat/ChatSessionList.vue'

defineProps({
  /** 侧栏是否可见。窄屏下侧栏是覆盖式抽屉，`open` 为真才滑入。 */
  open: { type: Boolean, default: false },
  /** 窄屏抽屉关闭时把整条导航移出可聚焦树，避免 Tab 进入屏幕外的链接。 */
  inert: { type: Boolean, default: false },
})

const emit = defineEmits(['close'])

const route = useRoute()
const router = useRouter()
const authStore = useAuthStore()
const chatStore = useChatStore()

onBeforeUnmount(() => {
  lastRouteName = route.name
})

const isChat = computed(() => route.name === 'chat')
// 对话页默认展示会话，但从特藏模块返回时展示完整导航：展厅里没有侧栏，回来只看到历史消息会失去方向。
const tab = ref(isChat.value && !DH_ROUTE_NAMES.includes(lastRouteName) ? 'sessions' : 'nav')
watch(isChat, (value) => {
  tab.value = value ? 'sessions' : 'nav'
})

const showLogin = ref(route.query.login === '1')
watch(
  () => route.query.login,
  (val) => {
    showLogin.value = val === '1'
  },
)

function closeLogin() {
  showLogin.value = false
  // 关掉后把 ?login=1 从地址里去掉：留着它，刷新或分享链接都会重新弹登录框。
  if (route.query.login || route.query.redirect) {
    const query = { ...route.query }
    delete query.login
    delete query.redirect
    router.replace({ path: route.path, query })
  }
}

function handleLogout() {
  authStore.logout()
  chatStore.clearLocalSessions()
  if (route.meta.requiresAuth) router.push('/chat')
  emit('close')
}

function handlePasswordChanged() {
  // 改密后后端已吊销全部 token：清理本地凭据并重新拉起登录框。
  handleLogout()
  showLogin.value = true
}

// 登录/登出后重置本地状态并重新拉取新身份的会话。只清本地：绝不能调用服务端
// 「清空全部会话」端点，否则每次登录都会把该账号的全部历史删掉一次。
// 监听账号 id 而不只是布尔值：同一标签页里从 A 换成 B 时 isAuthenticated 不会变化。
watch(
  () => `${authStore.isAuthenticated}:${authStore.user?.id || authStore.user?.username || ''}`,
  async () => {
    chatStore.clearLocalSessions()
    await chatStore.loadSessions().catch(() => {})
  },
)

/**
 * 侧边导航项，按分段组织。顺序与分段都是产品对读者的推荐动线，不是随手排的。
 *
 * 三条原则：
 *
 * 1) 管理项一律置底。 过滤是按角色做的，管理项若插在中间，管理员登录后
 *    读者侧各项的次序会被顶开 —— 同一份菜单在不同角色下位置不一致，
 *    肌肉记忆就用不上。置底后读者看到的相对顺序对所有人完全相同，
 *    管理项只是在末尾「多出来」。
 * 2) 按「使用频率 × 重要程度」降序，同功能域的项相邻。
 *    图书检索 → 借阅记录是同一个域（找书 → 我借了什么），拆开就断了动线。
 * 3) 分段标题是导航的一部分，不是装饰。 15 项平铺的扫读成本明显高于
 *    「基础 / 特色 / 个人 / 管理」四段。某段在当前角色下一项都不可见时，
 *    连同它的标题一起不渲染（见 `navGroups`）—— 否则学生会在「管理」
 *    这个空标题下面找不到任何东西。
 *
 * 图标必须两两不同：15 个条目里有两个同图标就会让人靠位置而不是图标去认（另注意
 * `AppIcon` 是名称到图形的映射表，写错的图标名不会报错，只是什么都不渲染）。
 */
const NAV_GROUPS = [
  {
    label: '基础服务',
    items: [
      { path: '/chat', name: 'chat', label: '智能问答', icon: 'message-circle' },
      { path: '/books', name: 'books', label: '馆藏检索', icon: 'search' },
      {
        path: '/borrowing',
        name: 'borrowing',
        label: '借阅记录',
        icon: 'file-text',
        authRequired: true,
      },
      { path: '/regulations', name: 'regulations', label: '规章制度', icon: 'clipboard-list' },
      { path: '/latest-news', name: 'latest-news', label: '最新消息', icon: 'info' },
      // 活动中心对游客开放阅读档案；排期活动与报名在页面内要求登录
      {
        path: '/activities',
        name: 'activities',
        label: '活动中心',
        icon: 'calendar',
      },
    ],
  },
  {
    label: '特色服务',
    items: [
      // 特藏面向所有读者（含游客）—— 地方文献是公共资源
      { path: '/special', name: 'special', label: '特藏数字人文', icon: 'building' },
      // 馆藏布局是公开信息（官网就挂着这张图），不设登录门槛
      { path: '/layout', name: 'layout', label: '馆藏布局', icon: 'layers' },
      // 空间使用面向所有登录读者（选座参考）—— 游客不可见
      { path: '/space', name: 'space', label: '空间使用分析', icon: 'map-pin', authRequired: true },
      { path: '/community', name: 'community', label: '学习社群', icon: 'user', authRequired: true },
    ],
  },
  {
    label: '个人数据',
    items: [
      // 长期记忆是个人数据（画像 / 偏好标签 / 推荐反馈），游客没有可看的记忆
      { path: '/memory', name: 'memory', label: '长期记忆', icon: 'clock', authRequired: true },
    ],
  },
  {
    label: '管理',
    items: [
      { path: '/knowledge', name: 'knowledge', label: '知识库', icon: 'book-open', adminOnly: true },
      { path: '/insights', name: 'insights', label: '馆藏分析', icon: 'bar-chart', adminOnly: true },
      { path: '/admin/sync', name: 'admin-sync', label: '同步管理', icon: 'refresh-cw', adminOnly: true },
      { path: '/admin/indexes', name: 'admin-indexes', label: '索引管理', icon: 'database', adminOnly: true },
      { path: '/admin', name: 'admin', label: '管理仪表盘', icon: 'target', adminOnly: true },
    ],
  },
]

function canSee(item) {
  if (item.adminOnly && !authStore.isAdmin) return false
  if (item.authRequired && !authStore.isAuthenticated) return false
  return true
}

/** 角色过滤后丢弃空段：留下空标题比不留更糟。 */
const navGroups = computed(() =>
  NAV_GROUPS.map((group) => ({ label: group.label, items: group.items.filter(canSee) })).filter(
    (group) => group.items.length > 0,
  ),
)

function isActive(name) {
  return route.name === name
}

/** 「智能问答」优先回到当前会话；没有会话（或游客）才落到 /chat 新对话。 */
function navTarget(item) {
  if (item.name === 'chat' && authStore.isAuthenticated && chatStore.currentSessionId) {
    return { name: 'chat', params: { sessionId: chatStore.currentSessionId } }
  }
  return item.path
}
</script>

<template>
  <aside id="app-sidebar" class="sidebar" :class="{ open }" :inert="inert">
    <div class="sidebar-brand">
      <AppIcon name="building" :size="22" />
      <span class="brand-text">AI 图书馆</span>
    </div>

    <div
      v-if="isChat"
      class="sidebar-tabs"
      :class="{ 'is-sessions': tab === 'sessions' }"
      role="group"
      aria-label="侧栏视图"
    >
      <button
        type="button"
        class="sidebar-tab"
        :class="{ active: tab === 'nav' }"
        :aria-pressed="tab === 'nav'"
        @click="tab = 'nav'"
      >
        导航
      </button>
      <button
        type="button"
        class="sidebar-tab"
        :class="{ active: tab === 'sessions' }"
        :aria-pressed="tab === 'sessions'"
        @click="tab = 'sessions'"
      >
        会话
      </button>
    </div>

    <div class="sidebar-body">
      <Transition name="sidebar-panel">
        <nav v-if="!isChat || tab === 'nav'" key="nav" class="sidebar-nav" aria-label="主导航">
          <template v-for="group in navGroups" :key="group.label">
            <p class="nav-group-label">{{ group.label }}</p>
            <router-link
              v-for="item in group.items"
              :key="item.name"
              :to="navTarget(item)"
              class="nav-item"
              :class="{ active: isActive(item.name) }"
              :aria-current="isActive(item.name) ? 'page' : undefined"
              @click="emit('close')"
            >
              <AppIcon :name="item.icon" :size="18" class="nav-icon" />
              <span class="nav-label">{{ item.label }}</span>
            </router-link>
          </template>
        </nav>

        <ChatSessionList v-else key="sessions" @selected="emit('close')" @new-chat="emit('close')" />
      </Transition>
    </div>

    <div class="sidebar-foot">
      <div class="sidebar-account" :class="{ 'sidebar-account--guest': !authStore.isAuthenticated }">
        <template v-if="authStore.isAuthenticated">
          <AccountPanel @logout="handleLogout" @password-changed="handlePasswordChanged" />
          <ThemeToggle />
        </template>
        <template v-else>
          <ThemeToggle />
          <button class="btn btn-cta btn-sm account-login" type="button" @click="showLogin = true">
            登录
          </button>
        </template>
      </div>
    </div>

    <LoginModal v-if="showLogin" @close="closeLogin" />
  </aside>
</template>

<style scoped>
/* 侧栏是白色工作区旁边唯一的浅灰面；与顶栏之间不再画一条横向分隔线。 */
.sidebar {
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  width: var(--sidebar-width);
  background: var(--color-sidebar-bg);
  border-right: 1px solid var(--color-sidebar-border);
  display: flex;
  flex-direction: column;
  z-index: var(--z-sidebar);
  transition: transform var(--transition-normal);
}

.sidebar-brand {
  height: var(--navbar-height);
  padding: 0 var(--space-5);
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-shrink: 0;
  color: var(--color-nav-text);
}

.brand-text {
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.01em;
  color: var(--color-nav-text);
}

/* 导航 / 会话切换：只在对话页出现。同一时间只显示一组，避免 15 个导航项
   把会话列表挤到首屏之外。浅蓝指示块随标签滑动，内容用淡入淡出交接。 */
.sidebar-tabs {
  position: relative;
  display: flex;
  gap: 2px;
  flex-shrink: 0;
  margin: 0 var(--space-3) var(--space-2);
  padding: 2px;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
}

.sidebar-tabs::before {
  content: '';
  position: absolute;
  z-index: 0;
  top: 2px;
  bottom: 2px;
  left: 2px;
  width: calc(50% - 3px);
  border-radius: var(--radius-full);
  background: var(--color-nav-active);
  pointer-events: none;
  transition: transform var(--transition-fast);
}

.sidebar-tabs.is-sessions::before {
  transform: translateX(calc(100% + 2px));
}

.sidebar-tab {
  position: relative;
  z-index: 1;
  flex: 1;
  padding: 5px 0;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  font-weight: var(--weight-medium);
  cursor: pointer;
  transition: color var(--transition-fast);
}

.sidebar-tab:hover {
  color: var(--color-text);
}

.sidebar-tab.active {
  color: var(--color-text);
}

/* 内容区固定占满剩余高度；两个面板在切换期间绝对定位、交叉淡化，
   外层高度不变，底部账户区不会跟着跳。 */
.sidebar-body {
  position: relative;
  display: flex;
  flex-direction: column;
  flex: 1;
  min-height: 0;
}

.sidebar-body > * {
  position: absolute;
  inset: 0;
}

/* 旧面板立即让位，新面板淡入并上移 4px：两组文字不重叠，
   切换时不会出现两套会话标题叠在一起的鬼影。 */
.sidebar-panel-enter-active {
  transition:
    opacity var(--transition-fast),
    transform var(--transition-fast);
}

.sidebar-panel-leave-active {
  transition: none;
}

.sidebar-panel-enter-from {
  opacity: 0;
  transform: translateY(4px);
}

.sidebar-nav {
  flex: 1;
  min-height: 0;
  padding: var(--space-1) 0 var(--space-4);
  overflow-y: auto;
  scrollbar-width: thin;
  scrollbar-color: color-mix(in srgb, var(--color-nav-text-muted) 22%, transparent) transparent;
}

/* 侧栏滚动条只做位置提示：细、透明轨道、低对比度滑块，悬停才稍微加深。 */
.sidebar-nav::-webkit-scrollbar {
  width: 6px;
}

.sidebar-nav::-webkit-scrollbar-track {
  background: transparent;
}

.sidebar-nav::-webkit-scrollbar-thumb {
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  background: color-mix(in srgb, var(--color-nav-text-muted) 22%, transparent);
  background-clip: content-box;
}

.sidebar-nav::-webkit-scrollbar-thumb:hover {
  background: color-mix(in srgb, var(--color-nav-text-muted) 38%, transparent);
  background-clip: content-box;
}

/* 分段标题：小、灰、拉开字距，只做导航不做装饰。
   与条目的左右内边距对齐（--space-5），视觉上才是一条竖线。 */
.nav-group-label {
  margin: var(--space-5) var(--space-5) var(--space-2);
  color: var(--color-nav-text-muted);
  font-size: var(--text-2xs);
  font-weight: var(--weight-semibold);
  letter-spacing: var(--tracking-label);
}

/* 第一段紧贴顶部：默认的上边距在首屏是白给的空隙 */
.nav-group-label:first-child {
  margin-top: 0;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  margin: 1px var(--space-3);
  border-radius: var(--radius-md);
  color: var(--color-nav-text-muted);
  font-size: var(--text-md);
  font-weight: var(--weight-medium);
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.nav-item:hover {
  color: var(--color-nav-text);
  background: var(--color-bg-subtle);
}

/* 激活态用浅蓝药丸，与对话页会话选中保持同一种选中语言。
   侧栏有十几项，整块涂亮蓝会让主行动点失效，因此只给极浅底色。 */
.nav-item.active {
  color: var(--color-nav-text);
  background: var(--color-nav-active);
}

.nav-icon {
  flex-shrink: 0;
  color: var(--color-nav-text-muted);
}

.nav-item:hover .nav-icon,
.nav-item.active .nav-icon {
  color: var(--color-nav-text);
}

.sidebar-foot {
  flex-shrink: 0;
  padding: var(--space-2) var(--space-3);
  border-top: 1px solid var(--color-sidebar-border);
}

.sidebar-account {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
}

.account-login {
  flex-shrink: 0;
  margin-left: auto;
}

/* 主题菜单在底部，向上升起；右缘与主题按钮对齐，底缘与账户菜单保持同一水平线。 */
.sidebar-foot :deep(.theme-menu) {
  top: auto;
  right: 0;
  bottom: calc(100% + 18px);
}

/* 游客态主题按钮在左端：继续右对齐会让 132px 宽的菜单伸出视口左侧。 */
.sidebar-account--guest :deep(.theme-menu) {
  left: 0;
  right: auto;
}

@media (max-width: 1023px) {
  .sidebar {
    transform: translateX(-100%);
    box-shadow: var(--shadow-lg);
  }

  .sidebar.open {
    transform: translateX(0);
  }
}

@media (min-width: 1024px) {
  /* 与上面 ≤1023px 的规则区间不重叠，没有需要强行压过的声明，故不用 !important */
  .sidebar {
    transform: translateX(0);
  }
}
</style>
