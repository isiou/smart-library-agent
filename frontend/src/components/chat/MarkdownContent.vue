<script setup>
import { computed } from 'vue'
import { renderMarkdown, renderStreaming } from '../../utils/markdown'

const props = defineProps({
  text: { type: String, default: '' },
  isStreaming: { type: Boolean, default: false },
  // 助手回答开启后，把正文里的 `[参考 N]` 渲染成上标角标，链到下方「参考来源」。
  citations: { type: Boolean, default: false },
})

/** 把 `[参考 N]`（含全角括号）变成上标角标 `<sup><a href="#src-N">N</a></sup>`。 */
function linkifyCitations(html) {
  return (
    html
      .replace(
        /(?:\[|［|【)\s*参考\s*(\d+)\s*(?:\]|］|】)/g,
        '<sup class="md-cite"><a href="#src-$1">$1</a></sup>',
      )
      // 模型偶尔把角标写成 Markdown 链接的文字（`[参考 1](URL)`），渲染后只剩锚文本。
      // 角标必须回指来源面板；原标题链接由模型另行给出，来源 URL 仍在面板里。
      .replace(/<a\s[^>]*>参考\s*(\d+)<\/a>/g, '<sup class="md-cite"><a href="#src-$1">$1</a></sup>')
  )
}

const rendered = computed(() => {
  const base = props.isStreaming
    ? renderStreaming(props.text)
    : { html: renderMarkdown(props.text), buffer: '' }
  if (!props.citations) return base
  return { html: linkifyCitations(base.html), buffer: base.buffer }
})
</script>

<template>
  <div class="markdown-body" v-html="rendered.html"></div>
  <pre v-if="rendered.buffer" class="stream-buffer">{{ rendered.buffer }}</pre>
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
  font-weight: 600;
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
  font-family: var(--font-mono), monospace;
  font-size: 0.9em;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--color-bg);
  border: 1px solid var(--color-border-light);
}

.markdown-body pre {
  margin: 0.5em 0;
  border-radius: var(--radius-md);
  overflow-x: auto;
}

.markdown-body pre code {
  display: block;
  padding: 12px 16px;
  background: #1e1e2e;
  color: #cdd6f4;
  border: none;
  font-size: 0.85em;
  line-height: 1.5;
}

.markdown-body blockquote {
  margin: 0.5em 0;
  padding: 4px 14px;
  border-left: 3px solid var(--color-primary);
  background: var(--color-bg);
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
  background: var(--color-bg);
  font-weight: 600;
}

.markdown-body hr {
  border: none;
  border-top: 1px solid var(--color-border);
  margin: 0.8em 0;
}

/* 流式缓冲块 */
.stream-buffer {
  margin: 0.5em 0;
  padding: 10px 14px;
  border-radius: var(--radius-md);
  background: #1e1e2e;
  color: #cdd6f4;
  font-family: var(--font-mono), monospace;
  font-size: 0.85em;
  line-height: 1.5;
  overflow-x: auto;
  white-space: pre-wrap;
}

/* 暗色主题微调 */
@media (prefers-color-scheme: dark) {
  .markdown-body pre code,
  .stream-buffer {
    background: #181825;
    color: #cdd6f4;
  }
}
</style>
