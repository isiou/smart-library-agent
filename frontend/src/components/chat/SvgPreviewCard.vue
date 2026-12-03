<script setup>
import { computed } from 'vue'

const props = defineProps({ cards: { type: Array, default: () => [] } })

const previews = computed(() =>
  props.cards
    .filter((card) => card?.kind === 'svg' && card.mode === 'preview')
    .flatMap((card) => card.items || [])
    .filter((item) => typeof item?.svg === 'string' && item.svg.length > 0)
    .map((item) => ({
      title: item.title || 'SVG 示意图',
      // SVG 只作为图像加载，绘图内容不会进入页面 DOM。
      src: 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(item.svg.toWellFormed()),
    })),
)
</script>

<template>
  <figure v-for="preview in previews" :key="preview.src" class="svg-preview-card">
    <figcaption>{{ preview.title }}</figcaption>
    <img :src="preview.src" :alt="preview.title" loading="lazy" decoding="async" />
  </figure>
</template>

<style scoped>
.svg-preview-card {
  min-width: 0;
  margin: var(--space-3) 0 0;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
}

.svg-preview-card figcaption {
  padding: var(--space-2) var(--space-3);
  border-bottom: 1px solid var(--color-border);
  font-weight: 600;
}

.svg-preview-card img {
  display: block;
  width: 100%;
  max-height: 34rem;
  object-fit: contain;
  background: white;
}
</style>
