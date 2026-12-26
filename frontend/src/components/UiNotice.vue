<script setup lang="ts">
import { Info, LoaderCircle, TriangleAlert } from '@lucide/vue'

// 异常需要立即播报，普通进度与提示采用非打断式反馈。
withDefaults(defineProps<{ tone?: 'error' | 'warning' | 'info' | 'busy' }>(), { tone: 'info' })
</script>

<template>
  <div class="notice" :class="tone" :role="tone === 'error' ? 'alert' : 'status'">
    <LoaderCircle v-if="tone === 'busy'" class="spin" />
    <Info v-else-if="tone === 'info'" />
    <TriangleAlert v-else />
    <div><slot /></div>
  </div>
</template>
