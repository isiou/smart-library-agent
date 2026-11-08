<script setup>
/**
 * 选择对话：勾选多条会话后批量置顶、取消置顶或删除。
 *
 * 选择态与操作都收在弹窗里；删除需要二次确认，避免一次误点清掉多条历史。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { extractErrorMessage } from '../../api/client'
import { notify } from '../../composables/useNotice'
import { useChatStore } from '../../stores/chat'
import { groupSessions } from '../../utils/sessionGroups'
import AppIcon from '../common/AppIcon.vue'
import ModalShell from '../common/ModalShell.vue'

const props = defineProps({
  show: { type: Boolean, default: false },
  sessions: { type: Array, default: () => [] },
})
const emit = defineEmits(['close', 'done'])

const store = useChatStore()
const selected = ref([])
const busy = ref(false)
const error = ref('')
const confirmingDelete = ref(false)
const confirmDeleteButton = ref(null)

const groups = computed(() => groupSessions(props.sessions))
const allIds = computed(() => groups.value.flatMap((group) => group.items.map((item) => item.id)))
const selectedIds = computed(() => selected.value)
const allSelected = computed(
  () => allIds.value.length > 0 && allIds.value.every((id) => selected.value.includes(id)),
)

watch(
  () => props.show,
  (value) => {
    if (!value) return
    selected.value = []
    busy.value = false
    error.value = ''
    confirmingDelete.value = false
  },
)

watch(confirmingDelete, (value) => {
  if (value) nextTick(() => confirmDeleteButton.value?.focus())
})

function toggle(id) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter((item) => item !== id)
    : [...selected.value, id]
  confirmingDelete.value = false
}

function toggleAll() {
  selected.value = allSelected.value ? [] : [...allIds.value]
  confirmingDelete.value = false
}

async function applyPin(pinned) {
  if (!selected.value.length || busy.value) return
  busy.value = true
  error.value = ''
  confirmingDelete.value = false
  try {
    await store.pinSessions(selected.value, pinned)
    notify(pinned ? '选中会话已置顶' : '已取消选中会话的置顶')
    emit('done')
  } catch (e) {
    error.value = extractErrorMessage(e, '批量操作失败')
  } finally {
    busy.value = false
  }
}

async function removeSelected() {
  if (!selected.value.length || busy.value) return
  if (!confirmingDelete.value) {
    confirmingDelete.value = true
    return
  }
  const ids = [...selected.value]
  busy.value = true
  error.value = ''
  try {
    await store.deleteSessions(ids)
    notify('选中会话已删除')
    emit('done')
  } catch (e) {
    error.value = extractErrorMessage(e, '删除会话失败')
    confirmingDelete.value = false
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <ModalShell :show="show" title="选择对话" max-width="560px" @close="emit('close')">
    <div class="picker-toolbar">
      <label class="picker-all">
        <input
          type="checkbox"
          :checked="allSelected"
          :disabled="!allIds.length || busy"
          @change="toggleAll"
        />
        <span>全选</span>
      </label>
      <span class="picker-count">已选 {{ selected.length }} 项</span>
    </div>

    <p v-if="error" class="notice-banner error" role="alert">
      <span class="banner-text">
        <AppIcon name="info" :size="15" />
        <span>{{ error }}</span>
      </span>
    </p>

    <div v-if="!groups.length" class="picker-empty">暂无可选择的会话</div>
    <div v-else class="picker-list">
      <section v-for="group in groups" :key="group.key" class="picker-group">
        <p class="picker-group-label">{{ group.label }}</p>
        <label v-for="session in group.items" :key="session.id" class="picker-item">
          <input
            type="checkbox"
            :checked="selected.includes(session.id)"
            :disabled="busy"
            @change="toggle(session.id)"
          />
          <span class="picker-title" :title="session.title || '新对话'">{{ session.title || '新对话' }}</span>
          <AppIcon v-if="session.pinned" name="pin" :size="12" class="picker-pin" />
        </label>
      </section>
    </div>

    <template #footer>
      <template v-if="confirmingDelete">
        <span class="picker-confirm" role="alert">确定删除选中的 {{ selected.length }} 条会话？</span>
        <button class="btn btn-secondary" type="button" :disabled="busy" @click="confirmingDelete = false">
          取消
        </button>
        <button
          ref="confirmDeleteButton"
          class="btn btn-danger"
          type="button"
          :disabled="busy"
          @click="removeSelected"
        >
          {{ busy ? '删除中…' : '确认删除' }}
        </button>
      </template>
      <template v-else>
        <button class="btn btn-secondary" type="button" :disabled="busy" @click="emit('close')">取消</button>
        <button
          class="btn btn-secondary"
          type="button"
          :disabled="!selected.length || busy"
          @click="applyPin(true)"
        >
          置顶
        </button>
        <button
          class="btn btn-secondary"
          type="button"
          :disabled="!selected.length || busy"
          @click="applyPin(false)"
        >
          取消置顶
        </button>
        <button
          class="btn btn-danger"
          type="button"
          :disabled="!selected.length || busy"
          @click="removeSelected"
        >
          删除
        </button>
      </template>
    </template>
  </ModalShell>
</template>

<style scoped>
.picker-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--color-border);
}

.picker-all,
.picker-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  min-width: 0;
  cursor: pointer;
}

.picker-count {
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.picker-list {
  max-height: 52vh;
  overflow-y: auto;
  padding-top: var(--space-2);
}

.picker-group {
  padding: var(--space-2) 0;
}

.picker-group-label {
  margin: 0 0 var(--space-1);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.picker-item {
  padding: var(--space-2) var(--space-1);
  border-radius: var(--radius-sm);
}

.picker-item:hover {
  background: var(--color-bg-subtle);
}

.picker-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  font-size: var(--text-sm);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.picker-pin {
  flex-shrink: 0;
  color: var(--color-primary-text);
}

.picker-empty {
  padding: var(--space-8) 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  text-align: center;
}

.picker-confirm {
  margin-right: auto;
  color: var(--color-error-text);
  font-size: var(--text-sm);
}
</style>
