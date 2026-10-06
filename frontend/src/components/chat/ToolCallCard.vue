<script setup>
import { computed, ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  toolName: { type: String, default: '' },
  result: { type: String, default: '' },
  running: { type: Boolean, default: false },
})

const expanded = ref(false)

// Keep names aligned with backend/app/tools/registry.py. The user-facing copy
// describes the task rather than exposing implementation/function names.
const TOOL_META = {
  get_current_datetime: { icon: 'clock', label: '查询当前时间', progress: '正在确认北京时间' },
  search_books: { icon: 'search', label: '检索馆藏图书', progress: '正在图书馆目录中查找' },
  get_book_detail: { icon: 'file-text', label: '查询图书详情', progress: '正在核对书目信息' },
  get_book_location: { icon: 'map-pin', label: '查询馆藏位置', progress: '正在查找书架与馆藏状态' },
  recommend_books: { icon: 'book-open', label: '筛选推荐图书', progress: '正在按需求筛选馆藏' },
  search_knowledge_base: { icon: 'clipboard-list', label: '查询服务与规章', progress: '正在查找相关服务说明' },
  search_latest_news: { icon: 'calendar', label: '查询图书馆最新消息', progress: '正在查找官网资讯与通知' },
  search_books_online: { icon: 'upload-cloud', label: '补充网络书目', progress: '正在查询公开网络信息' },
  remember_user_preference: { icon: 'plus', label: '更新阅读偏好', progress: '正在保存你的阅读偏好' },
  log_recommendation_feedback: { icon: 'check-circle', label: '记录推荐反馈', progress: '正在记录本次反馈' },
  generate_reading_promotion: { icon: 'send', label: '生成阅读推广内容', progress: '正在整理推广内容' },
  special_collection_search: { icon: 'building', label: '检索图书馆特藏', progress: '正在查找特藏资料' },
  collection_insights: { icon: 'bar-chart', label: '分析馆藏数据', progress: '正在汇总馆藏情况' },
  space_utilization: { icon: 'map-pin', label: '分析空间使用', progress: '正在汇总空间使用数据' },
  list_activities: { icon: 'calendar', label: '查询图书馆活动', progress: '正在查找近期活动' },
}

const tool = computed(
  () => TOOL_META[props.toolName] || { icon: 'loader', label: '查询相关资料', progress: '正在查询相关资料' },
)
const resultText = computed(() => (typeof props.result === 'string' ? props.result : ''))
const failed = computed(() => /^(Error:|.*(?:失败|无法记录|无法保存|未能完成))/.test(resultText.value.trim()))

function resultCount() {
  if (props.toolName === 'list_activities') {
    return Number(resultText.value.match(/共\s*(\d+)\s*条/)?.[1] || 0)
  }
  if (props.toolName === 'special_collection_search') {
    return Number(resultText.value.match(/共\s*(\d+)\s*条/)?.[1] || 0)
  }
  if (props.toolName === 'search_latest_news') {
    return Number(resultText.value.match(/共找到\s*(\d+)\s*条/)?.[1] || 0)
  }
  return (resultText.value.match(/^-\s*《/gm) || []).length
}

const summary = computed(() => {
  if (props.running) return tool.value.progress
  if (failed.value) return '本次未能完成，展开查看说明'
  if (/未找到|没有找到|暂无|未发现/.test(resultText.value)) return '没有找到匹配内容'
  const count = resultCount()
  if (props.toolName === 'list_activities' && count) return `找到 ${count} 场活动`
  if (props.toolName === 'special_collection_search' && count) return `找到 ${count} 条特藏资料`
  if (props.toolName === 'search_latest_news' && count) return `找到 ${count} 条已发布消息`
  if (props.toolName === 'search_books' && count) return `找到 ${count} 条馆藏书目`
  if (props.toolName === 'recommend_books' && count) return `已筛选 ${count} 本候选图书`
  if (props.toolName === 'search_knowledge_base') return '已查找相关服务说明或规章依据'
  if (props.toolName === 'remember_user_preference' && resultText.value.includes('已记录')) return '阅读偏好已更新'
  if (props.toolName === 'log_recommendation_feedback' && resultText.value.includes('已记录')) return '推荐反馈已记录'
  return '已完成'
})

const detailText = computed(() => {
  const plain = resultText.value.replace(/^\s*```(?:[\w+-]+)?\s*$/gm, '').trim()
  return plain.length > 12000 ? `${plain.slice(0, 12000)}\n\n（详情过长，已省略剩余内容）` : plain
})

const bookResults = computed(() => {
  if (!['search_books', 'recommend_books'].includes(props.toolName)) return []
  return [...detailText.value.matchAll(/(?:^|\n)-\s*《([^》]+)》([^\n]*)(?:\n([^\n-][^\n]*))?/g)].map(
    ([, title, metadata = '', extra = '']) => ({
      title: title.trim(),
      metadata: [metadata.trim(), extra.trim()].filter(Boolean).join(' · '),
    }),
  )
})
</script>

<template>
  <section class="tool-call-card" :class="{ running, failed }">
    <button
      class="tool-header"
      type="button"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <span class="tool-symbol">
        <AppIcon :name="tool.icon" :size="15" />
      </span>
      <span class="tool-copy">
        <span class="tool-label">{{ tool.label }}</span>
        <span class="tool-summary">{{ summary }}</span>
      </span>
      <span v-if="running" class="spinner" aria-label="处理中"></span>
      <AppIcon v-else-if="failed" name="info" :size="16" class="error-icon" />
      <AppIcon v-else name="check-circle" :size="16" class="done-icon" />
      <span class="toggle-icon">{{ expanded ? '收起' : '详情' }}</span>
    </button>
    <div v-if="expanded && resultText && !running" class="tool-body">
      <div v-if="bookResults.length" class="book-result-list">
        <article v-for="(book, index) in bookResults" :key="`${book.title}-${index}`" class="book-result">
          <span class="book-result-index">{{ String(index + 1).padStart(2, '0') }}</span>
          <div class="book-result-copy">
            <strong>{{ book.title }}</strong>
            <span v-if="book.metadata">{{ book.metadata }}</span>
          </div>
        </article>
      </div>
      <div v-else class="tool-result-text">{{ detailText }}</div>
    </div>
  </section>
</template>

<style scoped>
.tool-call-card {
  width: min(100%, 480px);
  max-width: 100%;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-surface);
}

.tool-call-card.running { border-color: var(--color-primary-light); }
.tool-call-card.failed { border-color: var(--color-error); }

.tool-header {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 9px 12px;
  border: 0;
  background: transparent;
  color: var(--color-text);
  text-align: left;
  cursor: pointer;
}

.tool-header:hover { background: var(--color-surface-hover); }
.tool-header:focus-visible { outline: 2px solid var(--color-primary); outline-offset: -2px; }

.tool-symbol {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  border-radius: 9px;
  background: var(--color-bg);
  color: var(--color-primary);
}

.tool-copy { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: 2px; }
.tool-label { font-size: var(--text-xs); font-weight: 600; }
.tool-summary { overflow: hidden; color: var(--color-text-muted); font-size: var(--text-xs); text-overflow: ellipsis; white-space: nowrap; }
.done-icon { color: var(--color-success); }
.error-icon { color: var(--color-error); }
.toggle-icon { color: var(--color-text-muted); font-size: var(--text-xs); }

.spinner {
  width: 15px;
  height: 15px;
  flex: 0 0 15px;
  border: 2px solid var(--color-primary-light);
  border-top-color: var(--color-primary);
  border-radius: 50%;
  animation: spin 0.7s linear infinite;
}

@keyframes spin { to { transform: rotate(360deg); } }

.tool-body {
  max-height: 280px;
  overflow: auto;
  padding: 12px 14px;
  border-top: 1px solid var(--color-border);
  background: var(--color-bg);
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
  line-height: 1.65;
}

.tool-result-text { white-space: pre-wrap; overflow-wrap: anywhere; font-family: inherit; }
.book-result-list { display: flex; flex-direction: column; gap: 7px; }
.book-result { display: flex; align-items: flex-start; gap: 10px; padding: 9px 10px; border: 1px solid var(--color-border); border-radius: var(--radius-sm); background: var(--color-surface); }
.book-result-index { flex: 0 0 auto; padding-top: 1px; color: var(--color-primary); font-size: 10px; font-weight: 700; }
.book-result-copy { display: flex; min-width: 0; flex-direction: column; gap: 4px; }
.book-result-copy strong { color: var(--color-text); font-size: var(--text-xs); font-weight: 600; overflow-wrap: anywhere; }
.book-result-copy span { color: var(--color-text-muted); font-size: 11px; line-height: 1.5; overflow-wrap: anywhere; }
</style>
