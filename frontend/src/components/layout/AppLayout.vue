<script setup>
import { computed, nextTick, onBeforeUnmount, onErrorCaptured, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import NavBar from './NavBar.vue'
import SideBar from './SideBar.vue'

const route = useRoute()
const sidebarOpen = ref(false)
const isMobile = ref(false)
const viewError = ref('')
// 递增它来强制重建 router-view 的页面组件（重新跑 setup / onMounted 取数）
const viewRetryKey = ref(0)
let mediaQuery = null

// 页面级错误只替换内容区，保留侧栏、导航与正在进行的流； 真正的整站资源加载失败由 router.onError 处理
onErrorCaptured((error, instance, info) => {
  console.error('Page render error:', error, info)
  viewError.value = '页面渲染失败，请重试或切换到其他页面。'
  return false
})

watch(
  () => route.fullPath,
  () => {
    viewError.value = ''
  },
)

// 「重试」要真正重新执行失败动作：清空错误横幅并重建页面组件，让它重新取数/渲染； 若错误是渲染期确定性异常，重建后会再次被 onErrorCaptured 捕获，用户再决定刷新
/** retryView信息 */
function retryView() {
  viewError.value = ''
  viewRetryKey.value += 1
}

/** 切换侧栏信息 */
function toggleSidebar() {
  sidebarOpen.value = !sidebarOpen.value
}

/** 关闭侧栏信息 */
function closeSidebar() {
  sidebarOpen.value = false
}

/** 同步Viewport信息 */
function syncViewport() {
  isMobile.value = mediaQuery ? mediaQuery.matches : false
  if (!isMobile.value) sidebarOpen.value = false
}

/** Keydown信息 */
function onKeydown(event) {
  if (event.key === 'Escape' && isMobile.value && sidebarOpen.value) closeSidebar()
}

// 移动端切路由时收起侧边栏
watch(() => route.path, closeSidebar)

// 抽屉打开后把焦点送进导航；关闭时还给汉堡按钮，否则焦点会留在 inert 区域
watch([sidebarOpen, isMobile], ([open, mobile]) => {
  document.body.style.overflow = open && mobile ? 'hidden' : ''
})

watch(sidebarOpen, async (open) => {
  if (!isMobile.value) return
  await nextTick()
  if (open) {
    const sidebar = document.querySelector('#app-sidebar')
    // 先找当前项（激活的标签 / 导航 / 会话），找不到再退回第一个可操作入口
    const target =
      sidebar?.querySelector('.sidebar-tab.active, .nav-item.active, .session-row.active .row-main') ||
      sidebar?.querySelector('.row-main, .nav-item, .sidebar-tab')
    target?.focus({ preventScroll: true })
  } else {
    document.querySelector('.hamburger')?.focus({ preventScroll: true })
  }
})

// 换页后把焦点移到 main，读屏用户才能知道内容已更新
const pageKey = computed(() => (route.name === 'chat' ? '/chat' : route.path))
let firstRoute = true
watch(pageKey, async () => {
  if (firstRoute) {
    firstRoute = false
    return
  }
  await nextTick()
  // 让同一轮路由变化里的抽屉关闭/焦点归还先完成，再把焦点交给新页面
  window.setTimeout(() => {
    if (!document.querySelector('.modal-panel')) {
      document.getElementById('main-content')?.focus({ preventScroll: true })
    }
  }, 0)
})

onMounted(() => {
  mediaQuery = window.matchMedia('(max-width: 1023px)')
  syncViewport()
  mediaQuery.addEventListener('change', syncViewport)
  document.addEventListener('keydown', onKeydown)
})

onBeforeUnmount(() => {
  mediaQuery?.removeEventListener('change', syncViewport)
  document.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = ''
})
</script>

<template>
  <!-- 全屏展厅（`meta.standalone`）只隐藏应用侧栏/顶栏，不换 `router-view` 实例 -->
  <div class="app-layout" :class="{ 'app-layout--standalone': route.meta.standalone }">
    <a class="skip-link" href="#main-content">跳到主要内容</a>
    <SideBar
      v-if="!route.meta.standalone"
      :open="sidebarOpen"
      :inert="isMobile && !sidebarOpen"
      @close="closeSidebar"
    />
    <div v-if="sidebarOpen && !route.meta.standalone" class="sidebar-overlay" @click="closeSidebar"></div>
    <div
      class="main-area"
      :class="{ 'main-area--standalone': route.meta.standalone }"
      :inert="isMobile && sidebarOpen"
    >
      <NavBar v-if="!route.meta.standalone" :sidebar-open="sidebarOpen" @toggle-sidebar="toggleSidebar" />
      <main
        id="main-content"
        tabindex="-1"
        class="content"
        :class="{
          'content--bleed': route.meta.fullBleed && !route.meta.standalone,
          'content--standalone': route.meta.standalone,
        }"
      >
        <div v-if="viewError" class="notice-banner error" role="alert">
          <span class="banner-text">{{ viewError }}</span>
          <button class="btn btn-secondary btn-sm" type="button" @click="retryView">重试</button>
        </div>
        <router-view v-else :key="viewRetryKey" />
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-layout {
  display: flex;
  min-height: 100vh;
}

/** 独立展厅：只改外壳宽度与底色，router-view 本身不搬家 */
.app-layout--standalone {
  min-height: 100vh;
  background: var(--dh-paper);
}

.content.content--standalone {
  padding: 0;
  max-width: none;
  display: block;
}

@media (min-width: 1024px) {
  .main-area.main-area--standalone {
    margin-left: 0;
  }
}

.main-area {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.content {
  flex: 1;
  /** 桌面端给 32px：规范里的版面节奏是「章节之间留白大、卡片之间留白小」， */
  padding: var(--space-8);
  max-width: var(--content-max);
  width: 100%;
  margin: 0 auto;
}

.content:focus {
  outline: none;
}

/** 需要铺满整块的页面（对话页）在路由上声明 `meta.fullBleed` */
.content--bleed {
  padding: 0;
  max-width: none;
  display: flex;
  min-height: 0;
}

.content--bleed > * {
  flex: 1;
  min-width: 0;
}

/** 移动端侧边栏遮罩 */
.sidebar-overlay {
  display: none;
}

@media (max-width: 1023px) {
  .sidebar-overlay {
    display: block;
    position: fixed;
    inset: 0;
    background: var(--overlay-bg);
    z-index: var(--z-sidebar-overlay);
    overscroll-behavior: contain;
    animation: fadeIn var(--transition-fast);
  }
}

/** 桌面端侧边栏常驻，主内容区让出它的宽度 */
@media (min-width: 1024px) {
  .main-area {
    margin-left: var(--sidebar-width);
  }
}

@media (max-width: 767px) {
  .content {
    padding: var(--space-4);
  }

  /** 对话页与独立展厅要铺满视口：这里的 `.content` 规则晚于上面的 */
  .content--bleed,
  .content--standalone {
    padding: 0;
  }
}
</style>
