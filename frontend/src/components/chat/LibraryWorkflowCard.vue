<script setup>
import { useRouter } from 'vue-router'
import AppIcon from '../common/AppIcon.vue'

defineProps({ cards: { type: Array, default: () => [] } })
const router = useRouter()

function openStep(step) {
  if (step?.to) router.push(step.to)
}
</script>

<template>
  <section
    v-for="card in cards.filter((item) => item?.kind === 'workflow' && item.items?.length)"
    :key="`${card.kind}-${card.mode}`"
    class="library-workflow"
    :aria-label="card.items[0].title"
  >
    <h3>{{ card.items[0].title }}</h3>
    <ol class="workflow-steps">
      <li v-for="(step, index) in card.items[0].steps" :key="`${index}-${step.title}`">
        <button v-if="step.to" type="button" class="workflow-step is-link" @click="openStep(step)">
          <span class="step-index">{{ index + 1 }}</span>
          <span class="step-copy"
            ><strong>{{ step.title }}</strong
            ><small>{{ step.description }}</small></span
          >
          <AppIcon name="arrow-right" :size="15" />
        </button>
        <div v-else class="workflow-step">
          <span class="step-index">{{ index + 1 }}</span>
          <span class="step-copy"
            ><strong>{{ step.title }}</strong
            ><small>{{ step.description }}</small></span
          >
        </div>
        <span v-if="index < card.items[0].steps.length - 1" class="step-connector" aria-hidden="true">
          <AppIcon name="arrow-right" :size="15" class="connector-icon" />
        </span>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.library-workflow {
  margin-top: var(--space-3);
  padding: var(--space-4);
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
}

.library-workflow h3 {
  margin: 0 0 var(--space-3);
  font-size: var(--text-base);
}

.workflow-steps {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.workflow-steps li {
  display: flex;
  flex-direction: column;
  align-items: center;
}

.workflow-step {
  display: flex;
  width: 100%;
  align-items: center;
  gap: var(--space-3);
  padding: 11px 13px;
  border: 0;
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  color: var(--color-text);
  text-align: left;
}

button.workflow-step {
  cursor: pointer;
}

.workflow-step.is-link:hover {
  background: var(--color-primary-light);
}

.step-index {
  display: grid;
  width: 27px;
  height: 27px;
  flex: 0 0 27px;
  place-items: center;
  border-radius: 50%;
  background: var(--color-primary-light);
  /* 序号是文字，要用 --color-primary-text：暗色下 --color-primary 只有 3.1:1，
     圆底上的小号数字会读不清。亮色两值相同，换用不影响观感。 */
  color: var(--color-primary-text);
  font-size: var(--text-sm);
  font-weight: var(--weight-semibold);
}

.step-copy {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 2px;
}

.step-copy small {
  color: var(--color-text-secondary);
  font-size: var(--text-xs);
}

.step-connector {
  display: grid;
  height: 19px;
  place-items: center;
  color: var(--color-text-muted);
}

.connector-icon {
  transform: rotate(90deg);
}
</style>
