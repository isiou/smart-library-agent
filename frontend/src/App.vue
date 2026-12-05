<script setup>
/** 应用根组件 */
import { NConfigProvider, dateZhCN, zhCN } from 'naive-ui'
import { onMounted } from 'vue'
import { useNaiveTheme } from './composables/useNaiveTheme'
import { startThemeSync } from './composables/useThemeMode'
import AppLayout from './components/layout/AppLayout.vue'
import NoticeHost from './components/common/NoticeHost.vue'
import { fatalError } from './utils/appError'

const { theme, overrides } = useNaiveTheme()

// 首帧的主题已由 index.html 的内联脚本写进 <html data-theme>； 这里接管后续：系统主题变化、跨标签页同步、以及手动切换
onMounted(startThemeSync)

/** reload信息 */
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
