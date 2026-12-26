<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { Check, Copy, TriangleAlert } from '@lucide/vue'
import UiButton from './UiButton.vue'

// 仅复制调用方传来的可见文本，反馈不改变标题和代码栏的布局。
const props = defineProps<{ value: string; label: string }>()
const feedback = ref('')
let timer: number | undefined

function reset() {
  window.clearTimeout(timer)
  feedback.value = ''
}

/** 拒绝剪贴板权限时保留原文，提示用户手动选择。 */
async function copy() {
  reset()
  const text = props.value
  let message: string
  try {
    await navigator.clipboard.writeText(text)
    message = '已复制'
  } catch {
    message = '请手动选择并复制'
  }
  if (props.value === text) {
    feedback.value = message
    timer = window.setTimeout(reset, 1800)
  }
}

watch(() => props.value, reset)
onBeforeUnmount(reset)
</script>

<template>
  <span class="copy-control">
    <UiButton size="icon" variant="ghost" :aria-label="label" :title="label" @click="copy">
      <Check v-if="feedback === '已复制'" class="mint" /><TriangleAlert v-else-if="feedback" /><Copy v-else />
    </UiButton>
    <span v-if="feedback" class="copy-feedback" role="status">{{ feedback }}</span>
  </span>
</template>
