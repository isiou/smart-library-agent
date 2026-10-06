<script setup>
/**
 * 虚拟馆员人格选择器与服务阶段说明（Tier 1.3 / 1.4）
 *
 * 赛题方向「（二）2 智能参考咨询与智慧馆员」要求方案包含虚拟馆员形象与人格设定、
 * 服务场景规划；「（二）3 全生命周期读者服务」要求按阶段提供服务。
 * 这个组件把两者呈现为可操作的界面，而不是埋在提示词里。
 */
import { computed, onMounted, ref } from 'vue'
import * as api from '../../api/insights'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'update:persona-info'])

const personas = ref([])
const defaultPersona = ref('')
const lifecycle = ref(null)
const open = ref(false)
const error = ref('')

const current = computed(
  () => personas.value.find((p) => p.key === props.modelValue) || personas.value[0] || null,
)

function choose(key) {
  emit('update:modelValue', key)
  emit('update:persona-info', personas.value.find((p) => p.key === key) || null)
  open.value = false
}

/** Why the stage was chosen — spelled out so reviewers can sanity-check it. */
const INFERRED_LABEL = {
  grade_year: '按入学年份推导',
  grade_label: '按年级标签推导',
  role: '按身份推导',
  none: '无数据，使用通用服务',
}

function inferredLabel(from) {
  return INFERRED_LABEL[from] || '未知来源'
}

function modalityLabel(modality) {
  return modality === 'speech' ? '语音 + 文字' : '文字'
}

onMounted(async () => {
  try {
    const data = await api.listPersonas()
    personas.value = data.items || []
    defaultPersona.value = data.default || ''
    const selected = personas.value.find((p) => p.key === props.modelValue) || personas.value.find((p) => p.key === defaultPersona.value) || null
    if (selected && selected.key !== props.modelValue) emit('update:modelValue', selected.key)
    emit('update:persona-info', selected)
  } catch (e) {
    error.value = e.response?.data?.detail || e.message || '无法加载馆员人格'
  }
  try {
    lifecycle.value = await api.getMyLifecycle()
  } catch {
    // 游客且未登录时也会返回；失败不阻塞对话
    lifecycle.value = null
  }
})
</script>

<template>
  <div class="persona-bar" @keydown.esc="open = false">
    <button class="persona-chip" :title="current?.tagline" :aria-expanded="open" aria-haspopup="listbox" @click="open = !open">
      <AppIcon :name="current?.avatar || 'bot'" :size="16" />
      <span>{{ current?.name || '馆员' }}</span>
      <span class="caret">▾</span>
    </button>

    <div v-if="lifecycle" class="stage-chip" :title="lifecycle.stage.focus.join('；')">
      <AppIcon name="user" :size="14" />
      <span>{{ lifecycle.stage.label }}</span>
    </div>

    <div v-if="open" class="persona-menu" role="listbox" aria-label="选择虚拟馆员">
      <p class="menu-title">选择虚拟馆员</p>
      <p class="menu-intro">选择回应风格；馆藏与规章等事实仍以检索结果为准。</p>
      <button
        v-for="p in personas"
        :key="p.key"
        class="persona-option"
        role="option"
        :aria-selected="p.key === modelValue"
        :class="{ active: p.key === modelValue }"
        @click="choose(p.key)"
      >
        <div class="option-head">
          <AppIcon :name="p.avatar" :size="18" />
          <strong>{{ p.name }}</strong>
          <span class="tagline">{{ p.tagline }}</span>
        </div>
        <p class="scenarios">服务场景：{{ p.scenarios.join(' · ') }}</p>
        <p class="modalities">交互方式：{{ p.modalities.map(modalityLabel).join(' / ') }}</p>
      </button>

      <div v-if="lifecycle" class="lifecycle-note">
        <p class="menu-title">当前服务阶段</p>
        <ul>
          <li v-for="item in lifecycle.stage.focus" :key="item">{{ item }}</li>
        </ul>
        <p class="source">
          依据：{{ lifecycle.grade || '（未填写年级）' }} ·
          {{ inferredLabel(lifecycle.inferred_from) }}
        </p>
      </div>

      <p v-if="error" class="error">{{ error }}</p>
    </div>
  </div>
</template>

<style scoped>
.persona-bar {
  position: relative;
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.persona-chip,
.stage-chip {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: 3px var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: 999px;
  background: var(--color-surface);
  color: var(--color-text);
  cursor: pointer;
  font-size: var(--text-sm);
}
.persona-chip:hover {
  border-color: var(--color-primary);
  color: var(--color-primary);
}
.stage-chip {
  cursor: default;
  color: var(--color-text-muted);
}
.caret {
  font-size: 10px;
  opacity: 0.6;
}
.persona-menu {
  position: absolute;
  top: calc(100% + 6px);
  left: auto;
  right: 0;
  z-index: 30;
  width: min(380px, calc(100vw - 24px));
  max-height: 70vh;
  overflow-y: auto;
  padding: var(--space-3);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  box-shadow: 0 8px 28px rgb(0 0 0 / 12%);
}
.menu-title {
  margin: 0 0 var(--space-2);
  font-size: var(--text-xs);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--color-text-muted);
}
.menu-intro {
  margin: 0 0 var(--space-3);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: 1.5;
}
.persona-option {
  display: block;
  width: 100%;
  text-align: left;
  padding: var(--space-2);
  margin-bottom: var(--space-2);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: transparent;
  cursor: pointer;
  color: var(--color-text);
}
.persona-option.active {
  border-color: var(--color-primary);
  background: var(--color-bg-subtle, #f5f7ff);
}
.option-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}
.tagline {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-left: auto;
  text-align: right;
}
.persona-option p {
  margin: var(--space-1) 0 0;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
}
.lifecycle-note {
  border-top: 1px solid var(--color-border);
  padding-top: var(--space-3);
  margin-top: var(--space-2);
}
.lifecycle-note ul {
  margin: 0 0 var(--space-2);
  padding-left: var(--space-4);
  font-size: var(--text-xs);
}
.source {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin: 0;
}
.error {
  color: #b91c1c;
  font-size: var(--text-xs);
}
</style>
