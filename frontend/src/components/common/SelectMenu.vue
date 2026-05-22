<script setup>
import { ref, computed, onMounted, onUnmounted } from 'vue'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  modelValue: { type: String, default: '' },
  options: { type: Array, default: () => [] },
  placeholder: { type: String, default: '请选择' },
})

const emit = defineEmits(['update:modelValue'])

const open = ref(false)
const menuRef = ref(null)
const selectedRef = ref(null)

const selectedLabel = computed(() => {
  const found = props.options.find((o) => o.value === props.modelValue)
  return found ? found.label : props.placeholder
})

function toggle() {
  open.value = !open.value
}

function select(val) {
  emit('update:modelValue', val)
  open.value = false
}

function onClickOutside(e) {
  if (menuRef.value && !menuRef.value.contains(e.target)) {
    open.value = false
  }
}

onMounted(() => document.addEventListener('click', onClickOutside))
onUnmounted(() => document.removeEventListener('click', onClickOutside))
</script>

<template>
  <div ref="menuRef" class="select-menu">
    <button ref="selectedRef" class="select-trigger" :class="{ open }" @click="toggle">
      <span class="select-value" :class="{ placeholder: !modelValue }">{{ selectedLabel }}</span>
      <span class="select-arrow" :class="{ open }">
        <svg
          width="10"
          height="10"
          viewBox="0 0 10 10"
          fill="none"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linecap="round"
        >
          <path d="M2 3.5l3 3 3-3" />
        </svg>
      </span>
    </button>
    <Transition name="drop">
      <div v-if="open" class="select-dropdown">
        <button
          v-for="opt in options"
          :key="opt.value"
          class="select-option"
          :class="{ active: opt.value === modelValue }"
          @click="select(opt.value)"
        >
          {{ opt.label }}
        </button>
        <div v-if="options.length === 0" class="select-empty">无选项</div>
      </div>
    </Transition>
  </div>
</template>

<style scoped>
.select-menu {
  position: relative;
  width: 100%;
}

.select-trigger {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 9px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  font-size: var(--text-base);
  font-family: inherit;
  background: var(--color-bg);
  color: var(--color-text);
  cursor: pointer;
  transition:
    border-color 0.15s,
    box-shadow 0.15s;
  text-align: left;
}
.select-trigger:hover {
  border-color: var(--color-text-muted);
}
.select-trigger.open,
.select-trigger:focus-visible {
  border-color: var(--color-primary);
  box-shadow: 0 0 0 3px var(--color-primary-ring);
  outline: none;
}

.select-value {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.select-value.placeholder {
  color: var(--color-text-muted);
  opacity: 0.6;
}

.select-arrow {
  flex-shrink: 0;
  color: var(--color-text-muted);
  display: flex;
  transition: transform 0.2s;
}
.select-arrow.open {
  transform: rotate(180deg);
}

.select-dropdown {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  right: 0;
  z-index: 50;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  box-shadow: 0 4px 16px rgba(0, 0, 0, 0.1);
  max-height: 240px;
  overflow-y: auto;
  padding: 4px;
}

.select-option {
  display: block;
  width: 100%;
  padding: 8px 10px;
  border: none;
  border-radius: 6px;
  font-size: var(--text-sm);
  font-family: inherit;
  background: transparent;
  color: var(--color-text);
  cursor: pointer;
  text-align: left;
  transition: background 0.1s;
}
.select-option:hover {
  background: var(--color-surface-hover);
}
.select-option.active {
  background: var(--color-primary);
  color: #fff;
  font-weight: 500;
}

.select-empty {
  padding: 12px;
  text-align: center;
  font-size: var(--text-sm);
  color: var(--color-text-muted);
}

.drop-enter-active,
.drop-leave-active {
  transition:
    opacity 0.12s ease,
    transform 0.12s ease;
}
.drop-enter-from,
.drop-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}
</style>
