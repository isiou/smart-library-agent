<script setup>
/**
 * 共享分页条。只负责页码与总数展示，数据加载由调用方在 `change` 事件里完成。
 * 页数多时（默认阈值 10 页）额外提供跳页输入 —— 大列表靠「下一页」是走不完的。
 */
import { computed, ref, watch } from 'vue'

const props = defineProps({
  page: { type: Number, required: true },
  pageSize: { type: Number, default: 20 },
  total: { type: Number, default: 0 },
  /** 超过多少页才显示跳页输入，避免三两页时多占一截控件。 */
  jumpAfterPages: { type: Number, default: 10 },
})

const emit = defineEmits(['change'])
const totalPages = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const showJump = computed(() => totalPages.value > props.jumpAfterPages)

// 跳页输入框跟随当前页；用户键入未提交的中间值不回写，避免输入被翻页顶掉。
const jump = ref(props.page)
watch(
  () => props.page,
  (value) => {
    jump.value = value
  },
)

function go(page) {
  if (page < 1 || page > totalPages.value || page === props.page) return
  emit('change', page)
}

function goJump() {
  // 清空输入框时 `Number('')` 是 0，夹到 1 会把用户从当前页莫名带回第一页。
  if (String(jump.value ?? '').trim() === '') return
  const target = Number(jump.value)
  if (!Number.isFinite(target)) return
  jump.value = props.page
  go(Math.min(Math.max(1, Math.round(target)), totalPages.value))
}
</script>

<template>
  <nav v-if="total > pageSize" class="pager" aria-label="分页">
    <button type="button" class="btn btn-secondary btn-sm" :disabled="page <= 1" @click="go(page - 1)">
      上一页
    </button>
    <span>第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 条</span>
    <button
      type="button"
      class="btn btn-secondary btn-sm"
      :disabled="page >= totalPages"
      @click="go(page + 1)"
    >
      下一页
    </button>
    <label v-if="showJump" class="pager-jump">
      跳至
      <input
        v-model.number="jump"
        type="number"
        min="1"
        :max="totalPages"
        @keyup.enter="goJump"
        @change="goJump"
      />
      页
    </label>
  </nav>
</template>

<style scoped>
.pager {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: var(--space-4);
  padding: var(--space-4) 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.pager-jump {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
}

.pager-jump input {
  width: 64px;
  padding: 3px 6px;
  border: 1px solid var(--color-border-input);
  border-radius: var(--radius-md);
  background: var(--color-surface);
  color: var(--color-text);
  font-size: var(--text-sm);
}

@media (max-width: 560px) {
  .pager {
    gap: var(--space-2);
    font-size: var(--text-xs);
    flex-wrap: wrap;
  }
}
</style>
