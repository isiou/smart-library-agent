<script setup>
defineProps({
  text: { type: String, default: '' },
})
</script>

<template>
  <span class="streaming-text">{{ text }}<span class="cursor">|</span></span>
</template>

<style scoped>
.streaming-text {
  white-space: pre-wrap;
  word-break: break-word;
}
.cursor {
  animation: blink 0.8s infinite;
  color: var(--primary);
  font-weight: 700;
}
@keyframes blink {
  0%,
  50% {
    opacity: 1;
  }
  51%,
  100% {
    opacity: 0;
  }
}
</style>
