<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import { useChatStore } from '../../stores/chat'
import { changePassword } from '../../api/auth'
import { extractErrorMessage } from '../../api/client'
import { notify } from '../../composables/useNotice'
import AppIcon from '../common/AppIcon.vue'
import LoginModal from '../common/LoginModal.vue'
import ModalShell from '../common/ModalShell.vue'
import ThemeToggle from '../common/ThemeToggle.vue'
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

const isChat = computed(() => route.name === 'chat')
// 对话页默认展示会话，其他页面展示服务导航。离开对话页时切回导航，
// 回来时再回到会话 —— 会话是这个页面最高频的动作。
const tab = ref(isChat.value ? 'sessions' : 'nav')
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

// ---- 修改密码 ----
// 弹窗没有 <form>，浏览器约束校验（minlength 等）不会执行 —— 所以下限必须写在
// 保存按钮的 :disabled 里（这是上轮 minlength 教训的直接应用）。
const showPwdModal = ref(false)
const pwdSaving = ref(false)
const pwdError = ref('')
const pwdForm = ref({ old: '', next: '', confirm: '' })

const canSubmitPwd = computed(
  () =>
    pwdForm.value.old.length > 0 &&
    pwdForm.value.next.length >= 6 &&
    pwdForm.value.next === pwdForm.value.confirm,
)
const pwdMismatch = computed(
  () => pwdForm.value.confirm.length > 0 && pwdForm.value.next !== pwdForm.value.confirm,
)

function openPwdModal() {
  pwdForm.value = { old: '', next: '', confirm: '' }
  pwdError.value = ''
  showPwdModal.value = true
}

function closePwdModal() {
  if (pwdSaving.value) return
  showPwdModal.value = false
  pwdError.value = ''
}

async function submitPwdChange() {
  if (!canSubmitPwd.value || pwdSaving.value) return
  pwdSaving.value = true
  pwdError.value = ''
  try {
    await changePassword(pwdForm.value.old, pwdForm.value.next)
    showPwdModal.value = false
    // 成功后后端已吊销全部会话：本地凭据必须同步清除并回到登录框，
    // 否则界面还显示"已登录"，而每个请求都在静默 401。
    notify('密码已修改，请重新登录')
    handleLogout()
    showLogin.value = true
  } catch (e) {
    // 400「原密码不正确」/ 422 长度校验：后端 detail 都是中文，直接展示。
    pwdError.value = extractErrorMessage(e, '修改密码失败')
  } finally {
    pwdSaving.value = false
  }
}

// 登录/登出后重置本地状态并重新拉取新身份的会话。只清本地：绝不能调用删库的
// deleteAllSessions()，否则每次登录都会把该账号的全部历史删掉一次。
// 监听账号 id 而不只是布尔值：同一标签页里从 A 换成 B 时 isAuthenticated 不会变化。
watch(
  () => `${authStore.isAuthenticated}:${authStore.user?.id || authStore.user?.username || ''}`,
  async () => {
    chatStore.clearLocalSessions()
    await chatStore.loadSessions().catch(() => {})
  },
)

const accountInitial = computed(() => (authStore.displayName || '?').slice(0, 1))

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
      <div class="sidebar-account">
        <template v-if="authStore.isAuthenticated">
          <span class="account-avatar" aria-hidden="true">{{ accountInitial }}</span>
          <span class="account-name" :title="authStore.displayName">{{ authStore.displayName }}</span>
          <ThemeToggle />
          <button class="account-action" type="button" title="修改密码" @click="openPwdModal">
            改密码
          </button>
          <button class="account-action" type="button" @click="handleLogout">退出</button>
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

    <!-- 修改密码：成功后所有会话被吊销，走与登出同一套清理并拉起登录框。
         校验全部写在保存按钮的 :disabled 里（无 <form>，浏览器约束校验不生效）。 -->
    <ModalShell
      v-if="showPwdModal"
      :show="true"
      title="修改密码"
      max-width="440px"
      @close="closePwdModal"
    >
      <div class="form-group">
        <label for="pwd-old">当前密码</label>
        <input
          id="pwd-old"
          v-model="pwdForm.old"
          type="password"
          autocomplete="current-password"
          class="form-input"
        />
      </div>
      <div class="form-group">
        <label for="pwd-new">新密码</label>
        <input
          id="pwd-new"
          v-model="pwdForm.next"
          type="password"
          autocomplete="new-password"
          class="form-input"
        />
        <p class="pwd-hint">至少 6 位</p>
      </div>
      <div class="form-group">
        <label for="pwd-confirm">确认新密码</label>
        <input
          id="pwd-confirm"
          v-model="pwdForm.confirm"
          type="password"
          autocomplete="new-password"
          class="form-input"
        />
        <p v-if="pwdMismatch" class="pwd-error" role="alert">两次输入的新密码不一致</p>
      </div>
      <p v-if="pwdError" class="notice-banner error" role="alert">
        <span class="banner-text">
          <AppIcon name="info" :size="15" />
          <span>{{ pwdError }}</span>
        </span>
      </p>
      <template #footer>
        <button class="btn btn-secondary" :disabled="pwdSaving" @click="closePwdModal">取消</button>
        <button class="btn btn-primary" :disabled="!canSubmitPwd || pwdSaving" @click="submitPwdChange">
          {{ pwdSaving ? '提交中…' : '确认修改' }}
        </button>
      </template>
    </ModalShell>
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
  padding: 8px var(--space-3);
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

.account-avatar {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 26px;
  flex-shrink: 0;
  border-radius: var(--radius-full);
  background: var(--color-bg-subtle);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  font-weight: var(--weight-semibold);
}

.account-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--text-sm);
  color: var(--color-text);
}

.account-action {
  flex-shrink: 0;
  padding: 4px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  cursor: pointer;
  transition:
    background var(--transition-fast),
    color var(--transition-fast);
}

.account-action:hover {
  background: var(--color-bg-subtle);
  color: var(--color-text);
}

.account-login {
  flex-shrink: 0;
  margin-left: auto;
}

/* 主题菜单在底部，向上升起；默认向下会超出视口。 */
.sidebar-foot :deep(.theme-menu) {
  top: auto;
  bottom: calc(100% + 6px);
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

/* 修改密码弹窗内的两处提示。.form-group/.form-input/.notice-banner 走全局定义，
   这里只补这两个 SideBar 特有的小类。 */
.pwd-hint {
  margin: var(--space-1) 0 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.pwd-error {
  margin: var(--space-1) 0 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}

/* 账户行多了一个「改密码」入口：两个动作按钮保持紧凑，名字列继续用省略号让位。 */
.account-action {
  white-space: nowrap;
}
</style>
