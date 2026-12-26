<script setup lang="ts">
import { LoaderCircle } from '@lucide/vue'

// 统一按钮层级、尺寸和等待态。其余原生属性、事件直接交给 button。
withDefaults(defineProps<{
  variant?: 'primary' | 'secondary' | 'ghost'
  size?: 'normal' | 'small' | 'icon'
  type?: 'submit' | 'button'
  busy?: boolean
  disabled?: boolean
}>(), { variant: 'secondary', size: 'normal', type: 'button' })
</script>

<template>
  <button :type="type" class="action" :class="[variant, size]" :disabled="disabled || busy"
    :aria-busy="busy || undefined">
    <LoaderCircle v-if="busy" class="spin" aria-hidden="true" />
    <slot />
  </button>
</template>
