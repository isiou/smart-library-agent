<script setup>
/**
 * 数据解读面板（空间解读 / 阅读画像共用）。
 *
 * 三条设计约束体现在这个组件里：
 * 1) 按钮触发，绝不自动生成 —— 一次调用要等大模型跑完，且按成功请求真实计费；
 * 2) 与确定性结论并排，并说明解读由模型生成、数字可能存在误差；
 * 3) 可疑数字要显式提示 —— 回填校验发现输入事实之外的数字时不隐藏。
 */
import { onMounted, ref } from 'vue'

import * as api from '../../api/analysis'
import { extractErrorMessage } from '../../api/client'
import { formatDateTime } from '../../utils/format'
import AppIcon from './AppIcon.vue'

const props = defineProps({
  scope: { type: String, required: true }, // 'space' | 'reader'
  canGenerate: { type: Boolean, default: true },
  hint: { type: String, default: '' },
})

const analysis = ref(null)
const loading = ref(false)
const cachedLoading = ref(false)
const error = ref('')

function describe(err) {
  // 404 是正常状态（还没生成过），不应当作错误展示。
  if (err?.response?.status === 404) return ''
  return extractErrorMessage(err, '解读生成失败')
}

async function loadCached() {
  cachedLoading.value = true
  try {
    analysis.value = props.scope === 'space' ? await api.getSpaceAnalysis() : await api.getReaderAnalysis()
  } catch (err) {
    // 404 是正常状态：还没生成过。其余错误必须显示 —— 把 500/断网伪装成
    // 「尚未生成」会让管理员以为没有缓存，点一次生成白等甚至重复计费。
    if (err?.response?.status === 404) {
      analysis.value = null
      return
    }
    error.value = describe(err)
  } finally {
    cachedLoading.value = false
  }
}

async function generate(force = false) {
  loading.value = true
  error.value = ''
  try {
    analysis.value =
      props.scope === 'space'
        ? await api.generateSpaceAnalysis(force)
        : await api.generateReaderAnalysis(force)
  } catch (err) {
    error.value = describe(err)
  } finally {
    loading.value = false
  }
}

onMounted(loadCached)
</script>

<template>
  <section class="ai-panel">
    <header
      class="ai-head"
      :class="{ 'ai-head--compact': !loading && !cachedLoading && !analysis && !error }"
    >
      <div class="ai-head-copy">
        <h3>
          <AppIcon name="bot" :size="16" />
          数据解读
        </h3>
        <p v-if="cachedLoading" class="ai-empty">
          <AppIcon name="loader" :size="13" />
          正在读取已生成的解读…
        </p>
        <p v-else-if="loading" class="ai-empty">
          <AppIcon name="loader" :size="13" />
          正在生成解读，请稍候…
        </p>
        <p v-else-if="!analysis && !error" class="ai-empty">
          {{ hint || '尚未生成解读，点击「生成解读」查看分析' }}
        </p>
      </div>
      <div class="ai-actions">
        <button
          v-if="canGenerate"
          class="btn"
          type="button"
          :disabled="loading || cachedLoading"
          @click="generate(!!analysis)"
        >
          <AppIcon name="refresh-cw" :size="14" />
          {{ loading ? '生成中…' : analysis ? '重新生成' : '生成解读' }}
        </button>
      </div>
    </header>

    <p v-if="error" class="ai-error" role="alert">{{ error }}</p>
    <p class="ai-disclaimer">解读由大模型生成，数字可能存在误差；请以确定性统计与原始记录为准。</p>

    <template v-if="analysis">
      <p v-if="analysis.stale" class="ai-warn">数据已更新，当前解读可能已过期，请重新生成</p>

      <p v-if="analysis.sufficient === false" class="ai-warn">样本量偏少，以下结论仅供参考</p>

      <h4 v-if="analysis.title" class="ai-title">{{ analysis.title }}</h4>
      <p v-if="analysis.summary" class="ai-summary">{{ analysis.summary }}</p>

      <div v-if="analysis.findings?.length" class="ai-block">
        <h5>观察</h5>
        <ul>
          <li v-for="(f, i) in analysis.findings" :key="i">
            <span class="point">{{ f.point }}</span>
            <span v-if="f.evidence" class="evidence">说明：{{ f.evidence }}</span>
          </li>
        </ul>
      </div>

      <div v-if="analysis.actions?.length" class="ai-block">
        <h5>建议</h5>
        <ul>
          <li v-for="(a, i) in analysis.actions" :key="i">
            <span class="point">{{ a.action }}</span>
            <span v-if="a.rationale" class="evidence">理由：{{ a.rationale }}</span>
          </li>
        </ul>
      </div>

      <p class="ai-meta">
        <template v-if="analysis.cached">（缓存结果）</template>
        <template v-if="analysis.generated_at">生成于 {{ formatDateTime(analysis.generated_at) }}</template>
      </p>
      <p v-if="analysis.scope_note" class="ai-scope">{{ analysis.scope_note }}</p>
    </template>
  </section>
</template>

<style scoped>
.ai-panel {
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  /* 左侧亮蓝竖线是这一块「AI 生成」的唯一标记：主色只做标记，不做底色。 */
  border-left: 2px solid var(--color-primary);
  border-radius: var(--radius-lg);
  padding: var(--space-4) var(--space-5);
}

.ai-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}

.ai-head--compact {
  margin-bottom: 0;
}

.ai-head-copy {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}

.ai-head h3 {
  font-size: var(--text-md);
  font-weight: var(--weight-semibold);
  margin: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}

.ai-title {
  font-size: var(--text-lg);
  font-weight: var(--weight-regular);
  margin: var(--space-2) 0 6px;
}

.ai-summary {
  font-size: var(--text-sm);
  line-height: 1.75;
  margin: 0 0 var(--space-3);
}

.ai-block {
  margin-bottom: var(--space-3);
}

.ai-block h5 {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin: 0 0 6px;
  font-weight: var(--weight-semibold);
  letter-spacing: 0.02em;
}

.ai-block ul {
  margin: 0;
  padding-left: 18px;
}

.ai-block li {
  margin-bottom: var(--space-2);
  font-size: var(--text-sm);
  line-height: 1.65;
}

.point {
  display: block;
}

.evidence {
  display: block;
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin-top: 2px;
}

.ai-error {
  color: var(--color-error-text);
  font-size: var(--text-sm);
  margin: 6px 0;
}

.ai-disclaimer {
  margin: 0 0 var(--space-1);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-body);
}

.ai-warn {
  background: var(--color-warning-bg);
  border-radius: var(--radius-sm);
  padding: 7px 10px;
  font-size: var(--text-xs);
  line-height: var(--leading-body);
  margin: 6px 0;
}

.ai-empty {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.ai-meta {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  margin: var(--space-2) 0 0;
}

.ai-scope {
  font-size: var(--text-xs);
  color: var(--color-text-muted);
  line-height: var(--leading-body);
  margin: 6px 0 0;
  padding-top: var(--space-2);
  border-top: 1px solid var(--color-border-light);
}
</style>
