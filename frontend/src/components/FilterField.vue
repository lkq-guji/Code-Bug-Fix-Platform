<script setup lang="ts">
import { ref } from 'vue'
import { Search, X } from '@lucide/vue'
import UiButton from './UiButton.vue'

// 所有列表共用查找、清空和焦点恢复逻辑。快捷键仅在对应页面处理。
const value = defineModel<string>({ required: true })
defineProps<{ label: string; placeholder?: string; shortcut?: string; clearLabel?: string }>()
const input = ref<HTMLInputElement>()
function focus() { input.value?.focus(); input.value?.select() }
function clear() { value.value = ''; focus() }
defineExpose({ focus })
</script>

<template>
  <div class="field-control filter-input">
    <Search aria-hidden="true" />
    <input ref="input" v-model="value" :aria-label="label" :placeholder="placeholder || label"
      autocomplete="off" spellcheck="false" @keydown.esc="clear" />
    <UiButton v-if="value" size="icon" variant="ghost" :aria-label="clearLabel || '清空搜索'" @click="clear">
      <X />
    </UiButton>
    <kbd v-else-if="shortcut" aria-hidden="true">{{ shortcut }}</kbd>
  </div>
</template>
