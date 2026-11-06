<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useAuthStore } from '../../stores/auth'
import AppIcon from '../common/AppIcon.vue'

defineProps({
  /** 侧栏是否可见。窄屏下侧栏是覆盖式抽屉，`open` 为真才滑入。 */
  open: { type: Boolean, default: false },
  /** 窄屏抽屉关闭时把整条导航移出可聚焦树，避免 Tab 进入屏幕外的链接。 */
  inert: { type: Boolean, default: false },
})

const emit = defineEmits(['close'])

const route = useRoute()
const authStore = useAuthStore()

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
 * 3) 分段标题是导航的一部分，不是装饰。 14 项平铺的扫读成本明显高于
 *    「基础 / 特色 / 个人 / 管理」四段。某段在当前角色下一项都不可见时，
 *    连同它的标题一起不渲染（见 `navGroups`）—— 否则学生会在「管理」
 *    这个空标题下面找不到任何东西。
 *
 * 图标必须两两不同：14 个条目里有两个同图标就会让人靠位置而不是图标去认（另注意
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
</script>

<template>
  <aside id="app-sidebar" class="sidebar" :class="{ open }" :inert="inert">
    <div class="sidebar-brand">
      <AppIcon name="building" :size="22" />
      <span class="brand-text">AI 图书馆</span>
    </div>
    <nav class="sidebar-nav" aria-label="主导航">
      <template v-for="group in navGroups" :key="group.label">
        <p class="nav-group-label">{{ group.label }}</p>
        <router-link
          v-for="item in group.items"
          :key="item.name"
          :to="item.path"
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
  </aside>
</template>

<style scoped>
/* 侧栏与顶栏同为官网的蓝底白字导航，和米黄纸底的内容区形成明确分区。 */
.sidebar {
  position: fixed;
  left: 0;
  top: 0;
  bottom: 0;
  width: var(--sidebar-width);
  background: var(--color-nav-bg);
  border-right: 1px solid var(--color-nav-border);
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
  border-bottom: 1px solid var(--color-nav-border);
  flex-shrink: 0;
  color: var(--color-nav-text);
}

.brand-text {
  font-size: var(--text-base);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.01em;
  color: var(--color-nav-text);
}

.sidebar-nav {
  flex: 1;
  padding: var(--space-4) 0;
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
  background: var(--color-nav-active);
}

/* 激活态用半透明白底 + 左侧一小条橙：橙是辅助行动色，只在这一处标记"你在这"。
   侧栏有十几项，整块涂橙会让主行动点失效。 */
.nav-item.active {
  color: var(--color-nav-text);
  background: var(--color-nav-active);
  box-shadow: inset 2px 0 0 var(--color-cta);
}

.nav-icon {
  flex-shrink: 0;
  color: var(--color-nav-text-muted);
}

.nav-item:hover .nav-icon,
.nav-item.active .nav-icon {
  color: var(--color-nav-text);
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
