<script setup>
defineProps({
  text: { type: String, default: '' },
})
</script>

<template>
  <span class="streaming-text">{{ text }}<span class="cursor"></span></span>
</template>

<style scoped>
.streaming-text {
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.7;
}

.cursor {
  display: inline-block;
  width: 2px;
  height: 1em;
  background: var(--color-primary);
  margin-left: 1px;
  vertical-align: text-bottom;
  animation: blink 0.8s infinite;
}
</style>
