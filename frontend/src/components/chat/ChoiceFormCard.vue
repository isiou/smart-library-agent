<script setup>
/** 对话中的选择表单卡片 */
import { computed, ref, watch } from 'vue'
import AppIcon from '../common/AppIcon.vue'

const props = defineProps({
  card: { type: Object, required: true },
  active: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})

const emit = defineEmits(['submit'])

const answers = ref({})
const showRequired = ref(false)

watch(
  () => props.card?.id,
  () => {
    answers.value = {}
    showRequired.value = false
  },
)

const questions = computed(() => (Array.isArray(props.card?.questions) ? props.card.questions : []))

/** selectedValues信息 */
function selectedValues(question) {
  const value = answers.value[question.id]
  if (question.type === 'multi') return Array.isArray(value) ? value : []
  return value ? [value] : []
}

/** selectedLabels信息 */
function selectedLabels(question) {
  const values = selectedValues(question)
  return (question.options || [])
    .filter((option) => values.includes(option.value))
    .map((option) => option.label)
}

/** 判断QuestionAnswered信息 */
function isQuestionAnswered(question) {
  return selectedValues(question).length > 0
}

const canSubmit = computed(
  () =>
    props.active &&
    !props.busy &&
    questions.value.every((question) => !question.required || isQuestionAnswered(question)),
)

/** 选择信息 */
function select(question, value) {
  if (!props.active) return
  answers.value = { ...answers.value, [question.id]: value }
}

/** 切换信息 */
function toggle(question, value, checked) {
  if (!props.active) return
  const current = selectedValues(question)
  const next = checked ? [...new Set([...current, value])] : current.filter((item) => item !== value)
  answers.value = { ...answers.value, [question.id]: next }
}

/**
 * 提交信息
 */
function submit() {
  showRequired.value = true
  if (!canSubmit.value) return
  const parts = questions.value.map((question) => {
    const labels = selectedLabels(question)
    return `${question.label}：${labels.join('、')}`
  })
  const prefix = (props.card.submit_prefix || '').trim()
  const subject = (props.card.submit_subject || props.card.title || '需求').trim()
  const lead = subject.startsWith('我的') ? subject : `我的${subject}`
  const message = `${lead}：${parts.join('；')}。${prefix}`.trim()
  emit('submit', message)
}
</script>

<template>
  <section class="choice-form" :class="{ inactive: !active }" :aria-label="card.title">
    <header class="choice-head">
      <div class="choice-title-row">
        <span class="choice-icon" aria-hidden="true">
          <AppIcon name="message-circle" :size="16" />
        </span>
        <h3>{{ card.title }}</h3>
      </div>
      <p v-if="card.description" class="choice-description">{{ card.description }}</p>
    </header>

    <fieldset
      v-for="question in questions"
      :key="question.id"
      class="choice-question"
      :disabled="!active || busy"
    >
      <legend>
        {{ question.label }}
        <span v-if="question.required" class="required-mark" aria-hidden="true">*</span>
      </legend>
      <div class="choice-options">
        <label v-for="option in question.options" :key="option.value" class="choice-option">
          <input
            v-if="question.type === 'multi'"
            type="checkbox"
            :name="`${card.id}-${question.id}`"
            :value="option.value"
            :checked="selectedValues(question).includes(option.value)"
            :disabled="!active || busy"
            @change="toggle(question, option.value, $event.target.checked)"
          />
          <input
            v-else
            type="radio"
            :name="`${card.id}-${question.id}`"
            :value="option.value"
            :checked="selectedValues(question)[0] === option.value"
            :disabled="!active || busy"
            @change="select(question, option.value)"
          />
          <span>{{ option.label }}</span>
        </label>
      </div>
      <p
        v-if="showRequired && question.required && !isQuestionAnswered(question)"
        class="choice-required"
        role="alert"
      >
        请选择「{{ question.label }}」
      </p>
    </fieldset>

    <p v-if="error" class="choice-error" role="alert">{{ error }}</p>
    <p v-if="!active" class="choice-inactive" role="status">这条表单已提交或会话已继续</p>

    <button
      v-if="active"
      class="btn btn-primary btn-sm choice-submit"
      type="button"
      :disabled="!canSubmit"
      @click="submit"
    >
      {{ busy ? '发送中…' : card.submit_label || '提交' }}
    </button>
  </section>
</template>

<style scoped>
.choice-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  margin-top: var(--space-3);
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.choice-form.inactive {
  background: var(--color-bg-subtle);
}

.choice-head {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.choice-title-row {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.choice-icon {
  display: inline-flex;
  color: var(--color-primary-text);
}

.choice-title-row h3 {
  margin: 0;
  color: var(--color-text);
  font-size: var(--text-base);
  font-weight: var(--weight-medium);
}

.choice-description {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
}

.choice-question {
  min-width: 0;
  margin: 0;
  padding: 0;
  border: 0;
}

.choice-question legend {
  margin-bottom: var(--space-2);
  padding: 0;
  color: var(--color-text-secondary);
  font-size: var(--text-sm);
  font-weight: var(--weight-medium);
}

.choice-options {
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.choice-option {
  display: flex;
  align-items: flex-start;
  gap: var(--space-2);
  padding: var(--space-1) 0;
  color: var(--color-text);
  font-size: var(--text-sm);
  line-height: var(--leading-normal);
  cursor: pointer;
}

.choice-option input {
  flex-shrink: 0;
  margin-top: 2px;
  accent-color: var(--color-primary);
}

.choice-required,
.choice-error {
  margin: var(--space-1) 0 0;
  color: var(--color-error-text);
  font-size: var(--text-xs);
}

.choice-inactive {
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
}

.choice-submit {
  align-self: flex-start;
}
</style>
