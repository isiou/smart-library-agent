<script setup>
/** 网页图片卡片：同源缓存地址、来源标注、失败占位与灯箱。 */
import { computed, ref } from 'vue'
import AppIcon from '../common/AppIcon.vue'
import BaseModal from '../common/BaseModal.vue'
import { safeExternalUrl } from '../../utils/url'

const props = defineProps({
  cards: { type: Array, default: () => [] },
})

const broken = ref(new Set())
const active = ref(null)

const groups = computed(() =>
  (props.cards || []).filter((card) => card?.kind === 'web_images' && card.items?.length),
)

function markBroken(item) {
  const next = new Set(broken.value)
  next.add(item.id)
  broken.value = next
}

function open(item) {
  if (!item?.path || broken.value.has(item.id)) return
  active.value = item
}

function close() {
  active.value = null
}

function sourceHref(item) {
  return safeExternalUrl(item?.source_url)
}
</script>

<template>
  <section v-for="(card, groupIndex) in groups" :key="groupIndex" class="web-images" aria-label="网页图片">
    <div class="web-image-grid" :class="`web-image-grid--${Math.min(card.items.length, 4)}`">
      <figure v-for="item in card.items" :key="item.id" class="web-image-item">
        <button
          v-if="!broken.has(item.id)"
          class="web-image-button"
          type="button"
          :aria-label="`查看图片：${item.alt || '网页图片'}`"
          @click="open(item)"
        >
          <img
            :src="item.path"
            :alt="item.alt || '网页图片'"
            loading="lazy"
            referrerpolicy="no-referrer"
            @error="markBroken(item)"
          />
        </button>
        <div
          v-else
          class="web-image-fallback"
          role="img"
          :aria-label="`图片加载失败：${item.alt || '网页图片'}`"
        >
          <AppIcon name="image" :size="24" />
        </div>
        <figcaption>
          <span>{{ item.alt || item.caption || '网页图片' }}</span>
          <a
            v-if="sourceHref(item)"
            :href="sourceHref(item)"
            target="_blank"
            rel="noopener noreferrer"
            class="web-image-source"
          >
            原网页 <AppIcon name="external-link" :size="11" />
          </a>
        </figcaption>
      </figure>
    </div>
  </section>

  <BaseModal v-if="active" :title="active.alt || '网页图片'" max-width="880px" @close="close">
    <img class="web-image-large" :src="active.path" :alt="active.alt || '网页图片'" />
    <div class="web-image-large-meta">
      <span>{{ active.alt || active.caption || '网页图片' }}</span>
      <a v-if="sourceHref(active)" :href="sourceHref(active)" target="_blank" rel="noopener noreferrer">
        查看原网页 <AppIcon name="external-link" :size="12" />
      </a>
    </div>
  </BaseModal>
</template>

<style scoped>
.web-images {
  margin-top: var(--space-3);
}

.web-image-grid {
  display: grid;
  gap: var(--space-2);
}

.web-image-grid--1 {
  grid-template-columns: minmax(0, 1fr);
  max-width: 520px;
}

.web-image-grid--2,
.web-image-grid--3,
.web-image-grid--4 {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}

.web-image-item {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: var(--space-1);
  margin: 0;
}

.web-image-button {
  display: block;
  width: 100%;
  padding: 0;
  overflow: hidden;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  cursor: zoom-in;
}

.web-image-button img {
  display: block;
  width: 100%;
  aspect-ratio: 16 / 9;
  object-fit: cover;
}

.web-image-fallback {
  display: flex;
  align-items: center;
  justify-content: center;
  aspect-ratio: 16 / 9;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-bg-subtle);
  /* 图标带 role="img" 与 aria-label，是「加载失败」这一事实的可视载体，
     不能用 --color-text-faint（该令牌只承载禁用态与非信息性装饰，
     在浅底上只有 2.4:1）。 */
  color: var(--color-text-muted);
}

.web-image-item figcaption {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--space-2);
  color: var(--color-text-muted);
  font-size: var(--text-xs);
  line-height: var(--leading-normal);
}

.web-image-source {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 2px;
  color: var(--color-primary-text);
  text-decoration: none;
}

.web-image-source:hover {
  text-decoration: underline;
}

.web-image-large {
  display: block;
  max-width: 100%;
  max-height: 70vh;
  margin: 0 auto;
  object-fit: contain;
}

.web-image-large-meta {
  display: flex;
  justify-content: space-between;
  gap: var(--space-3);
  margin-top: var(--space-3);
  color: var(--color-text-muted);
  font-size: var(--text-sm);
}

.web-image-large-meta a {
  color: var(--color-primary-text);
}

/* 外链悬停下划线：全局 a:hover 统一用文字色后，这条链接需要自己的可点反馈。 */
.web-image-large-meta a:hover {
  text-decoration: underline;
}

@media (max-width: 560px) {
  .web-image-grid--2,
  .web-image-grid--3,
  .web-image-grid--4 {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
