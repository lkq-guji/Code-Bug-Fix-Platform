<script setup lang="ts">
import { provide, computed, nextTick, onBeforeUnmount, onMounted, ref, reactive, shallowRef, watch } from 'vue'
import {
  ArrowLeft, ChevronDown, ChevronRight, CircleCheck, Clock3, Download, FileCode2,
  GitCommitHorizontal, LockKeyhole, PanelLeft, PanelRight, RefreshCw, TriangleAlert, WrapText, X,
} from '@lucide/vue'
import CopyButton from '../components/CopyButton.vue'
import FilterField from '../components/FilterField.vue'
import PaneDivider from '../components/PaneDivider.vue'
import UiButton from '../components/UiButton.vue'
import UiNotice from '../components/UiNotice.vue'
import { api, messageOf, type Definition, type FilePreview, type Preview, type SourceEntry } from '../api/workspace'
import FileGroup from '../components/FileGroup.vue'
import SourceViewer from '../components/SourceViewer.vue'
import RepairDesk from './RepairDesk.vue'
import ModuleAnalysis from './ModuleAnalysis.vue'
import '../preview.css'

import ModuleOverview from './ModuleOverview.vue'
type Draft = {issue:string; expected:string; stack:string}
async function switchScope(hit:import('../api/workspace').Hit,issue:string,expected:string) {
  try {
    const ticket=await api.freeze(scope.repo_id,{module:hit.module,profile:scope.profile},crypto.randomUUID())
    emit('prepared',await api.preview(ticket.index_id),{issue,expected,stack:hit.path+':'+hit.line})
  } catch(e) { window.alert(messageOf(e)) }
}
const page = ref('source')
provide('workspacePage', page)
const guide = ref<InstanceType<typeof ModuleOverview>>()
const props = defineProps<{ discover: boolean; draft?: Draft; tree: Preview; guided: string; canWrite: boolean }>()
const emit = defineEmits<{ prepared:[tree:Preview, input:Draft]; back: []; configure: []; version: [] }>()
const { snapshot } = props.tree
const scope = reactive(props.tree.scope) // 切换范围时重新挂载整个组件。
const details = ref<HTMLDialogElement>()
const desk = ref<InstanceType<typeof RepairDesk>>()
const analysis = ref<InstanceType<typeof ModuleAnalysis>>()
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
const expanded = ref({ source: true, readonly: false, excluded: false })
const filtering = computed(() => !!query.value.trim() || failedOnly.value)
let requestSerial = 0 // 递增序号还能识别 A、B、A 连续选择中的第一次响应。

// 桌面记住本次打开期间的面板宽度和显隐选择。手机切换面板不会关闭源码视图。
const shell = ref<HTMLElement>()
const viewport = ref(window.innerWidth)
const narrow = computed(() => viewport.value <= 960)
const filesVisible = ref(true)
const outlineVisible = ref(true)
const left = ref<number>()
const right = ref<number>()
const minWidth = 198
const maxWidth = computed(() => Math.min(520, Math.floor(viewport.value * 0.34)))
const filesWidth = computed(() => Math.min(maxWidth.value, left.value ?? Math.min(320, Math.max(228, Math.round(viewport.value * .19)))))
const outlineWidth = computed(() => Math.min(maxWidth.value, right.value ?? Math.min(385, Math.max(252, Math.round(viewport.value * .225)))))
const wrapped = ref(false)
const lineInput = ref<HTMLInputElement>()
const fileInput = ref<InstanceType<typeof FilterField>>()
const filterClosed = ref(new Set<string>())

// 搜索期间允许手动折叠分组，词条变化后再展开新的结果。
watch([query, failedOnly], () => filterClosed.value.clear())
function isExpanded(key: SourceEntry['access']) {
  return filtering.value ? !filterClosed.value.has(key) : expanded.value[key]
}
function toggleGroup(key: SourceEntry['access']) {
  if (!filtering.value) expanded.value[key] = !expanded.value[key]
  else if (filterClosed.value.has(key)) filterClosed.value.delete(key)
  else filterClosed.value.add(key)
}

/** 切换错误清单时展开目录，避免先前的筛选词隐藏解析失败的文件。 */
function toggleFailures() {
  failedOnly.value = !failedOnly.value
  if (failedOnly.value) query.value = ''
  filesVisible.value = true
  pane.value = 'files'
}

function resize() { viewport.value = window.innerWidth }

/** 只在可见工作台处理组合键，弹窗打开时不接管浏览器快捷键。 */
async function shortcuts(event: KeyboardEvent) {
  if (!shell.value?.getClientRects().length || details.value?.open || shell.value.querySelector('dialog[open]') || event.isComposing
      || event.altKey || event.shiftKey || !(event.ctrlKey || event.metaKey)) return
  const key = event.key.toLowerCase()
  if (key === 'p') {
    event.preventDefault()
    filesVisible.value = true
    pane.value = 'files'
    await nextTick()
    fileInput.value?.focus()
  } else if (key === 'g' && current.value) {
    event.preventDefault()
    pane.value = 'code'
    await nextTick()
    lineInput.value?.focus()
    lineInput.value?.select()
  }
}

const groups = computed(() => {
  const filter = query.value.trim().toLowerCase()
  const files = props.tree.files.filter(file =>
    file.path.toLowerCase().includes(filter) && (!failedOnly.value || file.error))
  // 生产源码从模块根显示，测试与排除项保留相对仓库路径，避免同名误选。
  return (['source', 'readonly', 'excluded'] as const).map(access => ({
    access, entries: files.filter(file => file.access === access),
    label: { source: '模块源码', readonly: '只读参考', excluded: '已排除' }[access],
    prefix: access === 'source' && scope.module !== '.' ? scope.module + '/' : '',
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

/** 只接受本范围已授权的文件编号，跨文件跳转时清除旧的目录过滤条件。 */
function visit(fileId: string, targetLine: number) {
  const file = props.tree.files.find(item => item.access === 'source' && item.file_id === fileId)
  if (!file) return
  query.value = ''
  failedOnly.value = false
  expanded.value.source = true
  openFile(file, targetLine)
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
onBeforeUnmount(() => {
  requestSerial++
  window.removeEventListener('resize', resize)
  window.removeEventListener('keydown', shortcuts)
})
onMounted(() => {
  if (props.draft?.stack && !props.draft.expected && props.draft.issue) analysis.value?.inspect(props.draft.issue,'',props.draft.stack)
  else if (props.draft) desk.value?.show(props.draft)
  else if (props.discover) guide.value?.show()
  else if (props.guided) analysis.value?.showExample(props.guided)
  window.addEventListener('resize', resize)
  window.addEventListener('keydown', shortcuts)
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
  <main v-show="page==='source'" ref="shell" class="preview-shell" :data-pane="pane">
    <div class="project-row">
      <UiButton size="icon" variant="ghost" aria-label="返回仓库工作台" title="返回仓库工作台" @click="emit('back')">
        <ArrowLeft />
      </UiButton>
      <div class="project-key">
        <strong class="truncate" :title="snapshot.relative_path">{{ snapshot.relative_path }}</strong>
        <span class="revision" :title="snapshot.revision"><GitCommitHorizontal />{{ snapshot.revision.slice(0, 8) }}</span>
        <span class="path-divider">/</span><code class="truncate" :title="scope.module">{{ scope.module === '.' ? '根目录文件' : scope.module }}</code>
      </div>
      <UiButton size="small" @click="guide?.show()">读懂代码</UiButton>
      <UiButton size="small" @click="desk?.show()">修复任务</UiButton>
      <UiButton size="small" variant="primary" @click="analysis?.show()">模块分析</UiButton>
      <UiButton size="small" @click="details?.showModal()">查看范围</UiButton>
      <div v-if="!narrow" class="panel-switches">
        <UiButton size="icon" variant="ghost" aria-label="切换文件目录" :aria-pressed="filesVisible"
          :title="filesVisible ? '隐藏文件目录' : '显示文件目录'" @click="filesVisible = !filesVisible"><PanelLeft /></UiButton>
        <UiButton size="icon" variant="ghost" aria-label="切换文件结构" :aria-pressed="outlineVisible"
          :title="outlineVisible ? '隐藏文件结构' : '显示文件结构'" @click="outlineVisible = !outlineVisible"><PanelRight /></UiButton>
      </div>
    </div>
    <div v-if="narrow" class="pane-tabs" role="group" aria-label="切换预览面板">
      <button :aria-pressed="pane === 'files'" @click="pane = 'files'">目录</button>
      <button :aria-pressed="pane === 'code'" @click="pane = 'code'">源码</button>
      <button :aria-pressed="pane === 'outline'" @click="pane = 'outline'">结构</button>
    </div>

    <div class="preview-panes">
      <section v-show="narrow ? pane === 'files' : filesVisible" class="browse-pane" aria-label="目录树"
        :style="{width: narrow ? '100%' : filesWidth + 'px'}">
        <h2 class="pane-title">文件目录</h2>
        <FilterField ref="fileInput" v-model="query" label="筛选文件" placeholder="筛选文件或路径"
          shortcut="Ctrl P" clear-label="清空文件筛选" />
        <div class="scroll-pane">
          <template v-for="group in groups" :key="group.access">
            <button class="group-head" :aria-expanded="isExpanded(group.access)" @click="toggleGroup(group.access)">
              <ChevronDown v-if="isExpanded(group.access)" /><ChevronRight v-else />
              {{ group.label }}<small class="count">{{ group.entries.length }}</small>
            </button>
            <FileGroup v-if="isExpanded(group.access)" :entries="group.entries" :prefix="group.prefix"
              :searching="filtering" :current="requested" @pick="openFile($event)" />
          </template>
          <p v-if="!groups.length" class="empty">没有匹配的文件</p>
        </div>
      </section>
      <PaneDivider v-if="!narrow && filesVisible" label="文件目录宽度" side="left" :size="filesWidth"
        :min="minWidth" :max="maxWidth" @resize="left = $event" @reset="left = undefined" />

      <section v-show="!narrow || pane === 'code'" class="editor-pane" aria-label="源码预览" :aria-busy="loading">
        <div v-if="loading" class="center-note" role="status"><RefreshCw class="spin" />读取固定提交</div>
        <div v-else-if="fileError" class="center-note" role="alert">
          {{ fileError }}<UiButton @click="retryFile">重新加载</UiButton>
        </div>
        <template v-else-if="current">
          <div class="file-bar">
            <div class="active-file">
              <FileCode2 /><strong class="truncate">{{ current.file.path.split('/').at(-1) }}</strong>
            </div>
            <span class="read-access"><LockKeyhole />只读</span>
            <UiButton size="icon" variant="ghost" aria-label="自动换行" :aria-pressed="wrapped"
              :title="wrapped ? '关闭自动换行' : '开启自动换行'" @click="wrapped = !wrapped"><WrapText /></UiButton>
            <CopyButton label="复制文件路径" :value="current.file.path" />
          </div>
          <code class="file-path" :title="current.file.path">{{ current.file.path }}</code>
          <UiNotice v-if="current.file.error" tone="error">{{ current.file.error }}</UiNotice>
          <SourceViewer ref="viewer" :key="current.file.file_id!" :content="current.content" :is-python="python"
            :wrap="wrapped" :initial-line="line" @position="remember" />
          <div class="code-footer">
            <span class="cursor" aria-live="polite">第 {{ line }} 行</span>
            <span>共 {{ lineCount }} 行</span>
            <span class="encoding">{{ current.encoding.toUpperCase() }}</span>
            <form @submit.prevent="jumpTo(inputLine)">
              <input ref="lineInput" v-model.number="inputLine" type="number" min="1" :max="lineCount"
                placeholder="行号" title="跳转到行号 (Ctrl G)" aria-label="跳转到行号" required />
              <button type="submit">跳转</button>
            </form>
          </div>
        </template>
      </section>

      <PaneDivider v-if="!narrow && outlineVisible" label="文件结构宽度" side="right" :size="outlineWidth"
        :min="minWidth" :max="maxWidth" @resize="right = $event" @reset="right = undefined" />
      <section v-show="narrow ? pane === 'outline' : outlineVisible" class="outline-pane" aria-label="文件结构"
        :style="{width: narrow ? '100%' : outlineWidth + 'px'}">
        <h2 class="pane-title">文件结构 <small v-if="current">{{ definitions.length }} 个定义</small></h2>
        <FilterField v-model="symbolFilter" label="筛选当前文件的定义" placeholder="筛选定义或导入"
          clear-label="清空定义筛选" />
        <div class="scroll-pane">
          <button v-for="item in definitions" :key="item.qualified_name + item.line_start"
            class="symbol-row" :aria-pressed="activeSymbol === item"
            :title="item.qualified_name + ' · 第 ' + item.line_start + ' 至 ' + item.line_end + ' 行'"
            @click="jumpSymbol(item)">
            <span class="symbol-kind" :class="item.kind">{{ labels[item.kind] }}</span>
            <code>{{ item.qualified_name }}</code><small>{{ item.definition_line }}</small>
          </button>
          <details v-if="imports.length" class="imports" :open="!!symbolFilter">
            <summary><ChevronRight />导入语句 <span class="count">{{ imports.length }}</span></summary>
            <button v-for="(item, index) in imports" :key="item.line_start + '-' + index" class="symbol-row"
              :title="item.name" @click="jumpSymbol(item)">
              <code>{{ item.name }}</code><small>{{ item.definition_line }}</small>
            </button>
          </details>
          <p v-if="!loading && !filteredSymbols.length" class="empty">
            {{ !current ? '请先选择文件' : symbolFilter ? '没有匹配的定义' : python ? '此文件没有可列出的定义' : '配置文件仅显示文本' }}
          </p>
        </div>
      </section>
    </div>

    <footer class="preview-status">
      <span>{{ scope.file_count }} 个许可文件</span>
      <span class="parsed"><CircleCheck />{{ tree.parsed }} 个解析成功</span>
      <button v-if="tree.failed" class="issue-link" :aria-pressed="failedOnly" @click="toggleFailures">
        <TriangleAlert />{{ failedOnly ? '显示全部' : tree.failed + ' 个解析异常' }}
      </button>
      <span v-if="snapshot.dirty" class="warn">已忽略未提交改动</span>
      <span v-if="scope.auto_profile" class="pending">可自动准备检查</span>
      <span v-else-if="scope.test_problem" class="pending" :title="scope.test_problem">可定位 · 测试未就绪</span>
      <span v-else-if="scope.blocker" class="pending" :title="scope.blocker"><Clock3 />待采集基线</span>
      <span v-else class="pending">{{ scope.status }}</span>
    </footer>

    <dialog ref="details" class="scope-dialog" aria-labelledby="scope-title" @close="exportError = ''">
      <div class="dialog-title">
        <h2 id="scope-title">分析范围</h2>
        <UiButton size="icon" variant="ghost" aria-label="关闭范围详情" @click="details?.close()"><X /></UiButton>
      </div>
      <dl>
        <dt>模块范围</dt><dd>{{ scope.module }}</dd>
        <dt>完整提交</dt><dd>{{ snapshot.revision }}</dd>
        <dt>测试配置</dt><dd>{{ scope.profile }}</dd>
        <dt>许可清单</dt><dd>{{ scope.file_count }} 个生产源文件</dd>
        <dt>范围外</dt><dd>{{ tree.outside }} 个条目</dd>
        <dt>快照编号</dt><dd>{{ snapshot.repo_id }}</dd>
        <dt>范围编号</dt><dd>{{ scope.scope_id }}</dd>
        <dt>索引编号</dt><dd>{{ scope.index_id }}</dd>
      </dl>
      <UiNotice v-if="scope.test_problem || scope.blocker">{{ scope.auto_profile ? '打开修复任务即可自动准备检查。' : scope.test_problem || scope.blocker }}</UiNotice>
      <UiNotice v-if="exportError" tone="error">{{ exportError }}</UiNotice>
      <div class="dialog-actions">
        <UiButton variant="primary" :busy="exporting" @click="exportScope">
          <Download v-if="!exporting" />{{ exporting ? '正在核对清单' : '导出分析范围' }}
        </UiButton>
      </div>
    </dialog>
  </main>
    <ModuleOverview ref="guide" :scope="scope" :can-write="canWrite" @visit="visit" @locate="analysis?.locate()"
      @inspect="(issue,expected,stack)=>analysis?.inspect(issue,expected,stack)" @check="desk?.show()" />
    <RepairDesk ref="desk" @prepared="(next,input)=>emit('prepared',next,input)" :tree="tree" :can-write="canWrite" @progress="Object.assign(scope, $event)"
      @locate="analysis?.locate()" @version="emit('version')" @configure="emit('configure')" />
    <ModuleAnalysis ref="analysis" :repo-id="scope.repo_id" @switch-scope="switchScope" :index-id="scope.index_id" :module-path="scope.module" @visit="visit" @repair="(issue, expected, stack) => desk?.show({ issue, expected, stack })" />

</template>
