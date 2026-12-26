<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Compartment, EditorState } from '@codemirror/state'
import { EditorView, highlightActiveLine, highlightActiveLineGutter, lineNumbers } from '@codemirror/view'
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { python } from '@codemirror/lang-python'
import { tags } from '@lezer/highlight'


const props = defineProps<{ content: string; isPython: boolean; initialLine: number; wrap: boolean }>()
const emit = defineEmits<{ position: [number] }>()
const host = ref<HTMLDivElement>()
let view: EditorView | undefined // 每次切换文件创建独立视图。

// 更改换行时仅重新配置这一项，不销毁光标、滚动位置或当前文件。
const wrapping = new Compartment()
const wrapMode = () => props.wrap ? EditorView.lineWrapping : []
watch(() => props.wrap, () => view?.dispatch({ effects: wrapping.reconfigure(wrapMode()) }))

// 代码由编辑器作为纯文本绘制，不把仓库内容送入 HTML 解析器。
const syntax = HighlightStyle.define([
  { tag: [tags.keyword, tags.modifier], color: 'var(--keyword)' },
  { tag: [tags.string, tags.special(tags.string)], color: 'var(--string)' },
  { tag: tags.comment, color: 'var(--muted)', fontStyle: 'italic' },
  { tag: [tags.function(tags.variableName), tags.definition(tags.variableName)], color: 'var(--accent)' },
  { tag: [tags.typeName, tags.className, tags.number, tags.bool], color: 'var(--warning)' },
  { tag: tags.operator, color: 'var(--operator)' },
])

/** 从目录、行号框及刷新恢复入口跳转时，共用 1 起算的行号。 */
function jump(number: number) {
  if (!view) return
  const row = view.state.doc.line(Math.max(1, Math.min(view.state.doc.lines, number)))
  view.dispatch({
    selection: { anchor: row.from },
    // 横向至少留出桌面版的行首内边距，缩到手机宽度后首字母仍在行号栏右侧。
    effects: EditorView.scrollIntoView(row.from, { y: 'center', x: 'start', xMargin: 18 }),
  })
}

onMounted(() => {
  if (!host.value) return
  view = new EditorView({
    parent: host.value,
    doc: props.content,
    extensions: [
      wrapping.of(wrapMode()),
      EditorState.readOnly.of(true), EditorView.editable.of(false),
      EditorView.contentAttributes.of({ 'aria-label': '固定提交的只读源码', tabindex: '0' }),
      lineNumbers(), highlightActiveLine(), highlightActiveLineGutter(),
      ...(props.isPython ? [python(), syntaxHighlighting(syntax)] : []),
      EditorView.updateListener.of(update => {
        // 用户选择文本时只更新位置，不再次分发跳转，保留复制操作。
        if (update.selectionSet) emit('position', update.state.doc.lineAt(update.state.selection.main.head).number)
      }),
    ],
  })
  jump(props.initialLine)
})

onBeforeUnmount(() => {
  view?.destroy()
  view = undefined
})
defineExpose({ jump })
</script>

<template>
  <div ref="host" class="source-viewer"></div>
</template>
