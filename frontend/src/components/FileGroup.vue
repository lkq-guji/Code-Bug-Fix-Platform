<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, ChevronRight, FileCode2, FileText, Folder, FolderOpen, LockKeyhole, TriangleAlert } from '@lucide/vue'
import type { SourceEntry } from '../api/workspace'

const props = defineProps<{
  entries: SourceEntry[]
  prefix: string
  current: string
  searching: boolean
}>()
const emit = defineEmits<{ pick: [SourceEntry] }>()
// 展开选择只保存在当前视图，过滤搜索时默认展开命中的父目录。
const expanded = ref(new Map<string, boolean>()) // 目录名按原字符串作为键，同名文件夹按层独立处理。

// 搜索命中时初始展开父目录，用户仍可手动收起，结束搜索后恢复原展开状态。
const searchExpanded = ref(new Map<string, boolean>())
watch(() => props.entries, () => searchExpanded.value.clear())
function toggle(name: string, rows: SourceEntry[]) {
  const state = props.searching ? searchExpanded : expanded
  state.value.set(name, !opened(name, rows))
}

// 以目录分隔符逐层分组，避免仅凭字符串前缀把 app 和 app_extra 合并。
const children = computed(() => {
  const directories = new Map<string, SourceEntry[]>()
  const files: SourceEntry[] = []
  for (const file of props.entries) {
    const relative = file.path.slice(props.prefix.length)
    const slash = relative.indexOf('/')
    if (slash < 0) {
      files.push(file)
      continue
    }
    const name = relative.slice(0, slash)
    if (!directories.has(name)) directories.set(name, [])
    directories.get(name)!.push(file)
  }
  return { directories: Array.from(directories), files }
})

/** 未手动操作过的目录自动展开到选中文件。搜索时展开所有命中的父目录。 */
function opened(name: string, rows: SourceEntry[]) {
  if (props.searching) return searchExpanded.value.get(name) ?? true
  return expanded.value.get(name) ?? rows.some(file => file.file_id === props.current)
}
</script>

<template>
  <ul class="file-group">
    <li v-for="[name, rows] in children.directories" :key="name">
      <button class="tree-row folder" :aria-expanded="opened(name, rows)" :title="prefix + name"
        @click="toggle(name, rows)">
        <ChevronDown v-if="opened(name, rows)" /><ChevronRight v-else />
        <FolderOpen v-if="opened(name, rows)" /><Folder v-else /><span>{{ name }}</span>
      </button>
      <FileGroup v-if="opened(name, rows)" :entries="rows" :prefix="prefix + name + '/'"
        :current="current" :searching="searching" @pick="emit('pick', $event)" />
    </li>
    <li v-for="file in children.files" :key="file.path">
      <!-- 排除项仅展示原因。其余文件始终按服务端生成的文件编号请求内容。 -->
      <button class="tree-row leaf" :class="{excluded: !file.file_id}" :disabled="!file.file_id"
        :title="file.path + ' · ' + (file.error || file.reason)" :aria-pressed="file.file_id === current" @click="emit('pick', file)">
        <FileCode2 v-if="file.path.endsWith('.py')" class="py-file" /><FileText v-else />
        <span>{{ file.path.slice(prefix.length) }}</span>
        <TriangleAlert v-if="file.error" class="alert-dot" />
        <LockKeyhole v-else-if="file.access === 'readonly'" class="tree-lock" />
      </button>
      <small v-if="!file.file_id" class="excluded-reason">{{ file.reason }}</small>
    </li>
  </ul>
</template>
