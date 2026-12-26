<script setup lang="ts">
import { ref } from 'vue'

// 两边的侧栏复用同一分隔条。靠右侧栏在向左拖拽时增宽，方向相反。
const props = defineProps<{
  label: string
  side: 'left' | 'right'
  size: number
  min: number
  max: number
}>()
const emit = defineEmits<{ resize: [width: number]; reset: [] }>()
const dragging = ref(false)
let startX = 0
let initial = 0

/** 捕获当前指针，即使拖出分隔条也能接收后续事件。 */
function start(event: PointerEvent) {
  if (event.button !== 0 || !event.isPrimary) return
  const divider = event.currentTarget as HTMLElement
  divider.setPointerCapture(event.pointerId)
  dragging.value = true
  startX = event.clientX
  initial = props.size
}

/** 按视口宽度限制侧栏，给编辑器留出可用空间。 */
function change(base: number, delta: number) {
  const target = base + (props.side === 'left' ? delta : -delta)
  emit('resize', Math.round(Math.min(props.max, Math.max(props.min, target))))
}
</script>

<template>
  <div class="pane-divider" :class="{dragging}" role="separator" tabindex="0" aria-orientation="vertical"
    :aria-label="label" :aria-valuenow="size" :aria-valuemin="min" :aria-valuemax="max"
    title="拖动调整宽度，双击复位" @dblclick="emit('reset')" @pointerdown="start"
    @pointermove="dragging && change(initial, $event.clientX - startX)" @lostpointercapture="dragging = false"
    @keydown.left.prevent="change(size, -16)" @keydown.right.prevent="change(size, 16)"
    @keydown.home.prevent="emit('resize', min)" @keydown.end.prevent="emit('resize', max)"
    @keydown.enter.prevent="emit('reset')" />
</template>
