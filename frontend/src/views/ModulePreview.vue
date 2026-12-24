<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  ArrowLeft, Braces, Check, ChevronDown, ChevronRight, CircleCheck, Clock3, CodeXml, Copy, Download, FileCode2,
  Files, FolderTree, GitCommitHorizontal, Hash, Info, ListTree, LockKeyhole, PanelLeft, RefreshCw,
  Search, TriangleAlert, X,
} from '@lucide/vue'
import { api, messageOf, type Definition, type FilePreview, type Preview, type SourceEntry } from '../api/workspace'
import FileGroup from '../components/FileGroup.vue'
import SourceViewer from '../components/SourceViewer.vue'
import '../preview.css'

const props = defineProps<{ tree: Preview }>()
const emit = defineEmits<{ back: [] }>()
const { scope, snapshot } = props.tree // 切换范围时重新挂载整个组件。
const details = ref<HTMLDialogElement>()
const exporting = ref(false) // 生成清单期间禁止重复下载。
const exportError = ref('') // 只在范围弹窗内显示导出异常。
const pane = ref<'files' | 'code' | 'outline'>('files')
const current = shallowRef<FilePreview>()
const viewer = ref<InstanceType<typeof SourceViewer>>()
const line = ref(1)
const requested = ref('') // 最新选中的文件编号，快速切换时丢弃过期结果。
const loading = ref(false)
const fileError = ref('')
const query = ref('')
const symbolFilter = ref('')
const inputLine = ref<number>()
const failedOnly = ref(false)
const copyStatus = ref('')
const expanded = ref({ source: true, readonly: false, excluded: false })
const filtering = computed(() => !!query.value.trim() || failedOnly.value)
let requestSerial = 0 // 递增序号还能识别 A、B、A 连续选择中的第一次响应。

const groups = computed(() => {
  const filter = query.value.trim().toLowerCase()
  const files = props.tree.files.filter(file =>
    file.path.toLowerCase().includes(filter) && (!failedOnly.value || file.error))
  // 生产源码从模块根显示，测试与排除项保留相对仓库路径，避免同名误选。
  return (['source', 'readonly', 'excluded'] as const).map(access => ({
    access, entries: files.filter(file => file.access === access),
    label: { source: '模块源码', readonly: '只读参考', excluded: '已排除' }[access],
    prefix: access === 'source' ? scope.module + '/' : '',
  })).filter(group => group.entries.length)
})

const lineCount = computed(() => current.value?.content.split(/\r\n?|\n/).length ?? 0)
const python = computed(() => !!current.value?.file.path.toLowerCase().endsWith('.py'))
const filteredSymbols = computed(() => {
  const filter = symbolFilter.value.toLowerCase().trim()
  return current.value?.symbols.filter(item => item.qualified_name.toLowerCase().includes(filter)) ?? []
})
const definitions = computed(() => filteredSymbols.value.filter(item => item.kind !== 'import'))
const imports = computed(() => filteredSymbols.value.filter(item => item.kind === 'import'))
const activeSymbol = computed(() => {
  // 嵌套方法优先于它所在的类，重名函数仍以实际行范围区分。
  const matches = definitions.value.filter(item => item.line_start <= line.value && item.line_end >= line.value)
  return matches.at(-1)
})
const labels = { class: '类', method: '方法', function: '函数', import: '导入' }

/** 恢复定位只保存标识和行号，不把文件内容写入本地存储。 */
function remember(value: number) {
  line.value = value
  if (!current.value) return
  sessionStorage.setItem('preview-position', JSON.stringify({
    index: scope.index_id, file: current.value.file.file_id, line: value,
  }))
}

/** 每次按文件标识向后端读取。失败时清除旧源码，防止文件名与内容错配。 */
async function openFile(entry: SourceEntry, position = 1, changePane = true) {
  if (!entry.file_id) return
  const id = entry.file_id
  const serial = ++requestSerial
  requested.value = id
  current.value = undefined
  fileError.value = ''
  symbolFilter.value = ''
  inputLine.value = undefined
  copyStatus.value = ''
  loading.value = true
  if (changePane) pane.value = 'code'
  try {
    const result = await api.file(scope.index_id, id)
    if (serial !== requestSerial) return
    current.value = result
    remember(Math.min(position, lineCount.value))
  } catch (reason) {
    if (serial === requestSerial) fileError.value = messageOf(reason)
  } finally {
    if (serial === requestSerial) loading.value = false
  }
}

/** 行号从 1 起算，先显示窄屏源码面板，再等待编辑器布局完成。 */
async function jumpTo(value?: number) {
  if (!value || !Number.isInteger(value) || value < 1 || value > lineCount.value) return
  pane.value = 'code'
  await nextTick()
  viewer.value?.jump(value)
  inputLine.value = undefined
}

/** 带装饰器的函数跳到定义行，结构提示仍展示装饰器所在的起始行。 */
function jumpSymbol(item: Definition) { jumpTo(item.definition_line) }

/** 不直接显示本机绝对路径，仅复制当前快照中的仓库相对路径。 */
async function copyPath() {
  const path = current.value?.file.path
  if (!path) return
  try {
    await navigator.clipboard.writeText(path)
    copyStatus.value = '已复制路径'
  } catch {
    copyStatus.value = '请手动复制路径'
  }
  window.setTimeout(() => { copyStatus.value = '' }, 1500)
}

/** 重新向后端核对权限，只下载联调字段，不打包浏览器当前显示的源码。 */
async function exportScope() {
  if (exporting.value) return
  exporting.value = true
  exportError.value = ''
  try {
    const manifest = await api.handoff(scope.index_id)
    if (!details.value?.open) return
    const file = new Blob([JSON.stringify(manifest, null, 2) + '\n'], { type: 'application/json' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(file)
    link.download = 'scope-' + manifest.snapshot.revision.slice(0, 12) + '-' + scope.scope_id.slice(0, 8) + '.json'
    link.click()
    window.setTimeout(() => URL.revokeObjectURL(link.href), 1000)
  } catch (reason) {
    exportError.value = messageOf(reason)
  } finally {
    exporting.value = false
  }
}

/** 加载失败后仍按原文件标识重试，避免把筛选框里的字符串作为路径。 */
function retryFile() {
  const previous = props.tree.files.find(item => item.file_id === requested.value)
  if (previous) openFile(previous)
}

// 退出账号或返回首页后，迟到的响应不能再次写入浏览位置。
onBeforeUnmount(() => { requestSerial++ })
onMounted(() => {
  let saved: { index?: string; file?: string; line?: number } = {}
  try {
    saved = JSON.parse(sessionStorage.getItem('preview-position') || '{}') ?? {}
  } catch {
    sessionStorage.removeItem('preview-position')
  }
  const source = props.tree.files.filter(item => item.access === 'source')
  // 初次进入选择模块根部的首个非空源码文件，不根据参考答案推荐目标。
  const remembered = saved.index === scope.index_id && saved.file
    ? props.tree.files.find(item => item.file_id === saved.file) : undefined
  const initial = remembered ?? source.find(item =>
    item.size && !item.path.endsWith('__init__.py') && !item.path.slice(scope.module.length + 1).includes('/'))
    ?? source.find(item => item.size) ?? source[0]
  if (initial) {
    expanded.value[initial.access] = true
    const position = remembered && Number.isSafeInteger(saved.line) && saved.line! > 0 ? saved.line! : 1
    openFile(initial, position, !!remembered)
  }
})
</script>

<template>
  <main class="preview-shell" :data-pane="pane">
    <div class="project-row">
      <button class="icon-btn back" aria-label="返回仓库工作台" @click="emit('back')"><ArrowLeft /></button>
      <div class="project-key">
        <strong>{{ snapshot.relative_path }}</strong>
        <span class="revision" :title="snapshot.revision"><GitCommitHorizontal />{{ snapshot.revision.slice(0, 8) }}</span>
        <span class="path-divider">/</span><code>{{ scope.module }}</code>
      </div>
      <button class="action" @click="details?.showModal()"><Info />查看范围</button>
    </div>
    <div class="preview-status">
      <span><Files />{{ scope.file_count }} 个许可文件</span>
      <span class="ok"><CircleCheck />{{ tree.parsed }} 个解析成功</span>
      <button v-if="tree.failed" class="issue-link" :aria-pressed="failedOnly"
        @click="failedOnly = !failedOnly; pane = 'files'">
        <TriangleAlert />{{ failedOnly ? '显示全部' : tree.failed + ' 个解析异常' }}
      </button>
      <span v-if="snapshot.dirty" class="warn">已忽略未提交改动</span>
      <span class="pending" :title="scope.blocker || ''"><Clock3 />基线和完整索引待接入</span>
    </div>
    <!-- 小屏使用同一组面板，切换时保留选中文件、行号与滚动位置。 -->
    <div class="pane-tabs">
      <button :aria-pressed="pane === 'files'" @click="pane = 'files'"><PanelLeft />目录</button>
      <button :aria-pressed="pane === 'code'" @click="pane = 'code'"><CodeXml />源码</button>
      <button :aria-pressed="pane === 'outline'" @click="pane = 'outline'"><ListTree />结构</button>
    </div>
    <div class="preview-panes">
      <section class="browse-pane" aria-label="目录树">
        <h2 class="pane-title"><FolderTree />文件目录</h2>
        <div class="input-box filter-input">
          <Search /><input v-model="query" aria-label="筛选文件" placeholder="筛选文件或路径" />
          <button v-if="query" class="icon-btn" aria-label="清空文件筛选" @click="query = ''"><X /></button>
        </div>
        <div class="scroll-pane">
          <template v-for="group in groups" :key="group.access">
            <button class="group-head" :aria-expanded="filtering || expanded[group.access]"
              @click="expanded[group.access] = !expanded[group.access]">
              <ChevronDown v-if="filtering || expanded[group.access]" /><ChevronRight v-else />
              {{ group.label }}<small>{{ group.entries.length }}</small>
            </button>
            <FileGroup v-if="filtering || expanded[group.access]" :entries="group.entries" :prefix="group.prefix"
              :searching="filtering" :current="requested" @pick="openFile($event)" />
          </template>
          <p v-if="!groups.length" class="minor">没有匹配的文件</p>
        </div>
      </section>
      <section class="editor-pane" aria-label="源码预览" :aria-busy="loading">
        <div v-if="loading" class="center-note" role="status"><RefreshCw class="spin" />读取固定提交</div>
        <div v-else-if="fileError" class="center-note" role="alert">
          {{ fileError }}<button class="action" @click="retryFile">重新加载</button>
        </div>
        <template v-else-if="current">
          <div class="file-bar">
            <FileCode2 /><strong>{{ current.file.path.split('/').at(-1) }}</strong>
            <button class="icon-btn" aria-label="复制文件路径" title="复制文件路径" @click="copyPath">
              <Check v-if="copyStatus" /><Copy v-else />
            </button>
            <small v-if="copyStatus" role="status">{{ copyStatus }}</small>
            <span><LockKeyhole />只读</span>
          </div>
          <code class="file-path" :title="current.file.path">{{ current.file.path }}</code>
          <div v-if="current.file.error" class="notice danger"><TriangleAlert />{{ current.file.error }}</div>
          <SourceViewer ref="viewer" :key="current.file.file_id!" :content="current.content" :is-python="python"
            :initial-line="line" @position="remember" />
          <div class="code-footer">
            <span class="cursor" aria-live="polite">第 {{ line }} 行</span><span>共 {{ lineCount }} 行</span>
            <span class="encoding">{{ current.encoding.toUpperCase() }}</span>
            <form @submit.prevent="jumpTo(inputLine)">
              <Hash /><input v-model.number="inputLine" type="number" min="1" :max="lineCount" placeholder="行号"
                aria-label="跳转到行号" required /><button>跳转</button>
            </form>
          </div>
        </template>
      </section>
      <section class="outline-pane" aria-label="文件结构">
        <h2 class="pane-title"><ListTree />文件结构 <small v-if="current">{{ definitions.length }} 个定义</small></h2>
        <div class="input-box filter-input">
          <Search /><input v-model="symbolFilter" placeholder="筛选当前文件" aria-label="筛选当前文件的定义" />
          <button v-if="symbolFilter" class="icon-btn" aria-label="清空定义筛选" @click="symbolFilter = ''"><X /></button>
        </div>
        <div class="scroll-pane">
          <button v-for="item in definitions" :key="item.qualified_name + item.line_start"
            class="symbol-row" :aria-pressed="activeSymbol === item"
            :title="item.qualified_name + ' · 第 ' + item.line_start + ' 至 ' + item.line_end + ' 行'"
            @click="jumpSymbol(item)">
            <span class="symbol-kind" :class="item.kind">{{ labels[item.kind] }}</span>
            <code>{{ item.qualified_name }}</code><small>{{ item.definition_line }}</small>
          </button>
          <details v-if="imports.length" class="imports" :open="!!symbolFilter">
            <summary>导入语句（{{ imports.length }}）</summary>
            <button v-for="item in imports" :key="item.line_start + item.name" class="symbol-row"
              :title="item.name" @click="jumpSymbol(item)">
              <Braces /><code>{{ item.name }}</code><small>{{ item.definition_line }}</small>
            </button>
          </details>
          <p v-if="!loading && !filteredSymbols.length" class="minor">
            {{ !current ? '请先选择文件' : symbolFilter ? '没有匹配的定义' : python ? '此文件没有可列出的定义' : '配置文件仅显示文本' }}
          </p>
        </div>
      </section>
    </div>
    <dialog ref="details" class="scope-dialog" aria-labelledby="scope-title" @close="exportError = ''">
      <div class="summary-head"><h2 id="scope-title">冻结范围</h2>
        <button class="icon-btn" aria-label="关闭范围详情" @click="details?.close()"><X /></button>
      </div>
      <dl>
        <dt>快照编号</dt><dd>{{ snapshot.repo_id }}</dd>
        <dt>完整提交</dt><dd>{{ snapshot.revision }}</dd>
        <dt>范围编号</dt><dd>{{ scope.scope_id }}</dd>
        <dt>索引编号</dt><dd>{{ scope.index_id }}</dd>
        <dt>测试配置</dt><dd>{{ scope.profile }}</dd>
        <dt>模块范围</dt><dd>{{ scope.module }}</dd>
        <dt>许可清单</dt><dd>{{ scope.file_count }} 个生产源文件</dd>
        <dt>范围外</dt><dd>{{ tree.outside }} 个条目</dd>
      </dl>
      <div class="notice"><Info />{{ scope.blocker }}。测试和配置仅供查看，排除项不可打开。</div>
      <p v-if="exportError" class="danger" role="alert">{{ exportError }}</p>
      <button class="action manifest" :disabled="exporting" @click="exportScope">
        <Download />{{ exporting ? '正在核对清单' : '导出联调清单' }}
      </button>
    </dialog>
  </main>
</template>
