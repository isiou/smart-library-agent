<script setup>
/**
 * 应用根组件。
 *
 * Naive UI 的主题适配层挂在这里：`useNaiveTheme` 把 style.css 的设计令牌
 * 翻译成 `NConfigProvider` 的主题覆盖，管理端面板里按需使用的 Naive 组件
 * （如 `NDataTable`）与页面其余部分共用同一套颜色与圆角。
 * 刻意不挂 `NGlobalStyle` —— body 底色与字号仍由 style.css 负责，
 * 两处都管必然漂移。全局轻提示走自写的 `useNotice` + NoticeHost；
 * `NMessageProvider` / `NDialogProvider` 已移除 —— 全仓没有 useMessage /
 * useDialog 的消费者，挂载只会留下两条死 Provider。
 */
import { NConfigProvider, dateZhCN, zhCN } from 'naive-ui'
import { onMounted } from 'vue'
import { useNaiveTheme } from './composables/useNaiveTheme'
import { startThemeSync } from './composables/useThemeMode'
import AppLayout from './components/layout/AppLayout.vue'
import NoticeHost from './components/common/NoticeHost.vue'
import { fatalError } from './utils/appError'

const { theme, overrides } = useNaiveTheme()

// 首帧的主题已由 index.html 的内联脚本写进 <html data-theme>；
// 这里接管后续：系统主题变化、跨标签页同步、以及手动切换。
onMounted(startThemeSync)

function reload() {
  window.location.reload()
}
</script>

<template>
  <n-config-provider :theme="theme" :theme-overrides="overrides" :locale="zhCN" :date-locale="dateZhCN">
    <div v-if="fatalError" class="fatal-screen" role="alert">
      <h1>页面暂时无法显示</h1>
      <p>{{ fatalError }}</p>
      <div class="fatal-actions">
        <button type="button" class="btn btn-primary" @click="reload">重新加载</button>
        <a class="btn btn-secondary" href="/">回到首页</a>
      </div>
    </div>
    <template v-else>
      <AppLayout />
      <NoticeHost />
    </template>
  </n-config-provider>
</template>

<style scoped>
.fatal-screen {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  padding: var(--space-6);
  text-align: center;
  background: var(--color-bg);
  color: var(--color-text);
}

.fatal-screen h1 {
  font-size: var(--text-xl);
}

.fatal-screen p {
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.fatal-actions {
  display: flex;
  gap: var(--space-3);
  margin-top: var(--space-2);
}
</style>
