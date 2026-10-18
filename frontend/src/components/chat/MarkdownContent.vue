<script setup>
import { computed } from 'vue'
import { renderMarkdown, renderStreaming } from '../../utils/markdown'

const props = defineProps({
  text: { type: String, default: '' },
  isStreaming: { type: Boolean, default: false },
})

const rendered = computed(() => {
  if (props.isStreaming) {
    return renderStreaming(props.text)
  }
  return { html: renderMarkdown(props.text), buffer: '' }
})
</script>

<template>
  <div class="markdown-body" v-html="rendered.html"></div>
  <pre v-if="rendered.buffer" class="stream-buffer">{{ rendered.buffer }}</pre>
</template>

<style>
/* ---- Markdown 正文样式（不能用 scoped：内容由 v-html 注入）---- */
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
  color: var(--color-primary);
  text-decoration: underline;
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
