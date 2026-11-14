<script setup>
import { computed } from 'vue'
import MermaidDiagram from './MermaidDiagram.vue'
import { renderMarkdown, renderStreaming, splitMermaidBlocks } from '../../utils/markdown'

const props = defineProps({
  text: { type: String, default: '' },
  isStreaming: { type: Boolean, default: false },
  // 助手回答开启后，把正文里的 `[参考 N]` 渲染成上标角标，链到下方「参考来源」。
  citations: { type: Boolean, default: false },
  // 本轮 sources 条数；null 表示不校验（独立渲染），0 表示无来源、必须剥离角标。
  citationCount: { type: Number, default: null },
})

const options = computed(() => ({ citations: props.citations, citationCount: props.citationCount }))
const rendered = computed(() =>
  props.isStreaming
    ? renderStreaming(props.text, options.value)
    : { html: renderMarkdown(props.text, options.value), buffer: '' },
)
// 非流式时把每个 block 的渲染结果缓存进 computed：组件重渲染不再对每个
// block 重新跑一遍 markdown-it 与高亮，长回答多代码块时开销才不会放大。
const blocks = computed(() =>
  props.isStreaming
    ? []
    : splitMermaidBlocks(props.text).map((block) => ({
        ...block,
        html: block.type === 'mermaid' ? '' : renderMarkdown(block.text, options.value),
      })),
)
</script>

<template>
  <template v-if="isStreaming">
    <div class="markdown-body" v-html="rendered.html"></div>
    <pre v-if="rendered.buffer" class="stream-buffer">{{ rendered.buffer }}</pre>
  </template>
  <template v-else>
    <template v-for="(block, index) in blocks" :key="index">
      <MermaidDiagram v-if="block.type === 'mermaid'" :code="block.text" />
      <div v-else class="markdown-body" v-html="block.html"></div>
    </template>
  </template>
</template>

<style>
/* 这一条必须是全局的：正文由 `v-html` 注入，那些元素拿不到 scoped 用的 data-v 属性，
   改成 scoped 后 `.markdown-body p` 之类会一条都不命中（要救回来得给每个后代选择器套 :deep()）。
   消费方（ChatBubble / SourceDetailView）都没有从自己的 scoped 样式里指向这些元素，
   所以不会串味，作用域靠 `.markdown-body` 前缀自己兜住。 */
.markdown-body {
  line-height: 1.75;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.markdown-body p {
  margin: 0 0 0.6em;
}
.markdown-body p:last-child {
  margin-bottom: 0;
}

.markdown-body h1,
.markdown-body h2,
.markdown-body h3 {
  font-weight: var(--weight-semibold);
  margin: 1em 0 0.4em;
}
.markdown-body h1 {
  font-size: 1.25em;
}
.markdown-body h2 {
  font-size: 1.1em;
}
.markdown-body h3 {
  font-size: 1em;
}

.markdown-body ul,
.markdown-body ol {
  padding-left: 1.5em;
  margin: 0.3em 0;
}

.markdown-body li {
  margin: 0.15em 0;
}

.markdown-body code {
  font-family: var(--font-mono);
  font-size: 0.875em;
  padding: 1px 5px;
  border-radius: var(--radius-xs);
  background: var(--color-surface-strong);
  border: 1px solid var(--color-border);
}

/* 代码块走"白卡片 + 发丝线 + 等宽字"：规范里所有代码面都用同一套表面，
   不用深色块 —— 深色块会在 slate 灰底上砸出一个洞，也和全站白卡片分层冲突。 */
.markdown-body pre {
  margin: 0.75em 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  overflow-x: auto;
}

.markdown-body pre code {
  display: block;
  padding: 16px 20px;
  background: transparent;
  color: var(--color-text);
  border: none;
  font-size: var(--text-sm);
  line-height: 1.65;
}

/* highlight.js 的语义类。库里没有引入官方主题（它们都是蓝紫冷色），
   这里用本项目的语义色令牌重新上色：`--color-accent`=关键字、
   `--color-success`=字符串、`--color-warning`=数字。 */
.markdown-body .hljs-comment,
.markdown-body .hljs-quote {
  color: var(--color-text-muted);
  font-style: italic;
}

.markdown-body .hljs-keyword,
.markdown-body .hljs-selector-tag,
.markdown-body .hljs-literal,
.markdown-body .hljs-doctag {
  color: var(--color-accent);
}

.markdown-body .hljs-string,
.markdown-body .hljs-attr,
.markdown-body .hljs-regexp {
  color: var(--color-success);
}

.markdown-body .hljs-number,
.markdown-body .hljs-built_in,
.markdown-body .hljs-symbol {
  color: var(--color-warning);
}

.markdown-body .hljs-title,
.markdown-body .hljs-section,
.markdown-body .hljs-function {
  color: var(--color-text);
  font-weight: var(--weight-semibold);
}

.markdown-body .hljs-variable,
.markdown-body .hljs-template-variable,
.markdown-body .hljs-params {
  color: var(--color-text-secondary);
}

.markdown-body blockquote {
  margin: 0.6em 0;
  padding: 6px 16px;
  border-left: 2px solid var(--color-primary);
  background: var(--color-bg-subtle);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  color: var(--color-text-secondary);
}

.markdown-body a {
  color: var(--color-primary-text);
  text-decoration: underline;
}

/* 内联引用角标：`[参考 N]` → 上标小圆点，链到下方来源列表 */
.markdown-body .md-cite {
  margin: 0 1px;
  font-size: 0.7em;
  line-height: 0;
  vertical-align: super;
}
.markdown-body .md-cite a {
  display: inline-block;
  min-width: 1.35em;
  padding: 0 0.32em;
  color: var(--color-primary-text);
  text-align: center;
  text-decoration: none;
  background: var(--color-primary-light);
  border-radius: var(--radius-full);
}
.markdown-body .md-cite a:hover {
  text-decoration: none;
  filter: brightness(0.96);
}

.markdown-body img {
  display: block;
  max-width: 100%;
  height: auto;
  margin: 0.6em 0;
  border-radius: var(--radius-sm);
}

.markdown-body table {
  display: block;
  max-width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
  margin: 0.5em 0;
  font-size: 0.9em;
}

.markdown-body th,
.markdown-body td {
  padding: 6px 12px;
  border: 1px solid var(--color-border);
}

.markdown-body th {
  background: var(--color-bg-subtle);
  font-weight: var(--weight-semibold);
}

.markdown-body hr {
  border: none;
  border-top: 1px solid var(--color-border);
  margin: 0.8em 0;
}

/* 流式缓冲块：与正式代码块同一套表面，只是还没有高亮 */
.stream-buffer {
  margin: 0.75em 0;
  padding: 16px 20px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  background: var(--color-surface);
  color: var(--color-text);
  font-family: var(--font-mono);
  font-size: var(--text-sm);
  line-height: 1.65;
  overflow-x: auto;
  white-space: pre-wrap;
}
</style>
