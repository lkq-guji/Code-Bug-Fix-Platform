<script setup lang="ts">
import { inject, type Ref } from 'vue'
import { Trash2, Undo2 } from '@lucide/vue'
import examplePatch from '../alpha.diff?raw'
import { computed, ref, onBeforeUnmount } from 'vue'
import TestFeedback from './TestFeedback.vue'
import UiButton from '../components/UiButton.vue'
import { inModule, defaultExpected, outsideHit, discoverRepo, type Hit, api, connect, send, messageOf, type Preview } from '../api/workspace'
import type { components } from '../api/schema'

const metricNames: Record<string, string> = {
  symbol_reference_accuracy: '符号引用定位正确率',
  impact_rollback_coverage: '影响范围与撤销方法覆盖率',
  local_test_pass_rate: '项目自带测试通过率',
  generated_test_pass_rate: '平台生成测试通过率',
  mean_resolution_time_ms: '平均任务耗时',
  first_function_hit_rate: '首位函数命中率',
}
type M = components['schemas']
const { tree, canWrite } = defineProps<{ tree: Preview; canWrite: boolean }>()
const emit = defineEmits<{ prepared:[result:Preview, input:{issue:string;expected:string;stack:string}]; progress: [M['IndexProgress']]; locate: []; configure: []; version: [] }>()
const { scope, snapshot } = tree
const generated = scope.profile === 'auto_checks'
async function automate() {
  if (!scope.auto_profile) return
  const ticket = await api.freeze(scope.repo_id, {module:scope.module, profile:scope.auto_profile}, crypto.randomUUID())
  await post('/indexes/'+ticket.index_id+'/prepare', {})
  emit('prepared', await api.preview(ticket.index_id), {issue:issue.value, expected:expected.value || defaultExpected, stack:stack.value})
}
const alphaExample = snapshot.revision === '507a96cec8ae16be42a1dacdc77400736ca54299'
function useFailure(id:string) {
  stack.value = ''
  if (alphaExample && id.endsWith('::test_auto_partial_alpha')) {
    issue.value = 'render_image 自动输出时 colormap 的 alpha 为 50，返回 JPEG 丢失透明度'
    expected.value = '保留半透明像素，自动返回 PNG，完全不透明继续返回 JPEG'
    return
  }
  const calls = scope.failure_hints?.[id] || []
  issue.value = ('检查失败 ' + id + (calls.length ? '，相关函数 ' + calls.join('、') : '')).slice(0,4000)
  expected.value = '修复该失败项，保持原先通过的检查继续通过'
}
const index = '/indexes/' + scope.index_id
const page = inject<Ref<string>>('workspacePage')!
const modal = ref<HTMLElement>()
const busy = ref(''), error = ref(''), issue = ref(''), expected = ref(''), stack = ref('')
const tab = ref('diff')
const confirming = ref(false)
async function localEdit() {
  const a = attempt.value!, t = task.value!
  const action = a.local_applied ? 'undo' : 'apply'
  await post('/attempts/'+a.attempt_id+'/local', {action,patch_id:a.patch_id,run_id:run.value!.run_id,version:t.version})
  confirming.value = false
  await openTask(t.task_id)
}
const targets = ref<Record<string,string>>({})
const selected = ref(''), manual = ref(false), diff = ref(''), reason = ref(''), target = ref('')
const truth = ref(''), source = ref('historical'), approved = ref(false)
const task = ref<M['TaskDetail']>(), attempt = ref<M['AttemptDetail']>(), run = ref<M['RunDetail']>()
const report = ref<M['SuiteReport']>(), history = ref<M['TaskSummary'][]>([])
const filter = ref('')
function leaveFor(action: 'locate' | 'configure' | 'version') {
  page.value = 'source'
  if (action === 'locate') emit('locate')
  if (action === 'configure') emit('configure')
  if (action === 'version') emit('version')
}

const states: Record<string, string> = {
  locating: '正在定位', awaiting_target: '待选择函数', generating: '正在生成修改方案',
  validated: '待检查改动', testing: '正在测试', review: '验证完成', published: '已创建草稿',
  failed: '未通过', rejected: '修改被拒绝', cancelling: '取消中', cancelled: '已取消',
  interrupted: '已中断', passed: '通过', queued: '排队中', running: '运行中',
  finished: '已完成', timed_out: '已超时', skipped: '跳过', missing: '缺失',
  error: '执行出错', pending: '等待确认', unknown: '状态待核实',
}
const steps = ['确认问题', '选择函数', '检查改动', '验证结果']
const step = computed(() => {
  if (!task.value) return 0
  if (run.value || ['testing', 'review', 'published'].includes(task.value.status)) return 3
  if (attempt.value?.diff || task.value.status === 'validated') return 2
  return 1
})
const chosen = computed(() => task.value?.candidates.find(c => c.id === selected.value))

function explain(candidate: M['Candidate']) {
  const [ranking, ...lines] = candidate.reason.split('\n')
  const snippet = lines.join('\n')
  const terms = (task.value?.issue + ' ' + task.value?.expected).match(/[a-zA-Z][a-zA-Z0-9_]+/g) || []
  const hits = [...new Set(terms.filter(word => snippet.toLowerCase().includes(word.toLowerCase())))]
  if (ranking.includes('栈帧命中')) return '定位线索指向这里，建议先检查对应代码。'
  if (hits.length) return '代码片段中出现了问题里的 ' + hits.slice(0, 3).join('、') + '。'
  if (ranking.startsWith('hybrid') && !ranking.includes('语义 —')) return '语义检索发现了与问题描述相近的代码。'
  return '关键词检索找到了相关代码，请展开核对。'
}

function newTask() {
  if (deleted.value) act('读取历史', () => list(false))
  reset()
  issue.value = expected.value = stack.value = ''
  modal.value?.scrollTo(0, 0)
}
const visible = computed(() => history.value.filter(t => [states[t.status] || t.status,t.status,t.task_id,t.issue].some(v => v.includes(filter.value.trim()))))
const latest = computed(() => task.value?.attempts.at(-1)?.attempt_id)
const current = computed(() => latest.value === attempt.value?.attempt_id)
const blockedByGit = computed(() => {
  const failures = attempt.value?.checks.filter(item => !item.passed) || []
  const saved = attempt.value
  if (!saved?.diff || saved.patch_id || saved.runs.length || !failures.length) return false
  const legacy = failures.some(item => item.name === 'cleanup')
  return failures.every(item => ['worktree','cleanup'].includes(item.name)
    || (legacy && item.name === 'actual_diff' && item.line == null && item.message === '应用后的差异未通过空白检查'))
})
const canRecheck = computed(() => current.value && blockedByGit.value && (
  (task.value?.status === 'rejected' && attempt.value?.status === 'rejected')
  || (task.value?.status === 'interrupted' && attempt.value?.status === 'failed')
))
async function recheck() {
  await post('/attempts/'+latest.value+'/recheck', {})
  await openTask(task.value!.task_id)
}
const available = computed(() => (!latest.value || current.value) && !canRecheck.value && task.value && ['awaiting_target','failed','rejected','interrupted'].includes(task.value.status) && task.value.attempts.length < 3)
const post = <T,>(path: string, body: object) => send<T>(path,'POST',body,crypto.randomUUID())
let timer: number | undefined

async function act(label: string, fn: () => Promise<void>) {
  if (busy.value) return
  busy.value = label
  error.value = ''
  try { await fn() } catch (e) { error.value = messageOf(e) }
  finally { busy.value = '' }
}
async function progress() {
  const value = await send<M['IndexProgress']>(index)
  emit('progress', value)
  return value
}
const deleted = ref(false)
function processing(row: M['TaskSummary']) {
  return ['locating', 'generating', 'testing', 'cancelling'].includes(row.status)
}

async function changeHistory(row: M['TaskSummary']) {
  const remove = !deleted.value
  if (remove && !window.confirm(`删除这条历史任务？\n${row.issue.slice(0, 100)}\n任务编号 ${row.task_id.slice(0, 8)} · ${states[row.status]}\n可从「已删除」恢复。代码、测试和报告会保留。`)) return
  await act(remove ? '正在删除' : '正在恢复', async () => {
    await post('/tasks/'+row.task_id+'/history', {version: row.version, deleted: remove})
    history.value = history.value.filter(item => item.task_id !== row.task_id)
    if (task.value?.task_id === row.task_id) newTask()
    if (!history.value.length) filter.value = ''
  })
}

async function list(showDeleted = deleted.value) {
  const rows: M['TaskSummary'][] = []
  let cursor = '0'
  while (cursor) {
    const page = await send<M['TaskPage']>('/tasks?repo_id='+scope.repo_id+'&deleted='+showDeleted+'&limit=100&cursor='+cursor)
    rows.push(...page.items.filter(row => row.index_id === scope.index_id))
    cursor = page.next_cursor || ''
  }
  if (showDeleted !== deleted.value) filter.value = ''
  deleted.value = showDeleted
  history.value = rows
}
function reset() {
  redirect.value=undefined
  alternatives.value=[]
  window.clearTimeout(timer)
  task.value = attempt.value = run.value = report.value = undefined
  targets.value = {}
  approved.value = manual.value = confirming.value = false
  diff.value = reason.value = selected.value = truth.value = target.value = ''
  error.value = ''
}
async function loadAttempt(id: string) {
  const a = await send<M['AttemptDetail']>('/attempts/'+id)
  const last = a.runs.at(-1)
  const detail = last ? await send<M['RunDetail']>('/runs/'+last) : undefined
  attempt.value = a
  run.value = detail
  report.value = undefined
  target.value = truth.value = ''
  approved.value = false
  confirming.value = false
  tab.value = last ? 'results' : 'diff'
}
async function openTask(id: string) {
  const data = await send<M['TaskDetail']>('/tasks/'+id)
  reset()
  task.value = data
  selected.value = data.candidates[0]?.id || ''
  if (latest.value) {
    await loadAttempt(latest.value)
    const original = data.candidates.find(c=>attempt.value?.impact?.[0]?.endsWith(' · '+c.symbol))
    if (original) selected.value=original.id
  }
  if (data.status === 'review') targets.value = await send<Record<string,string>>('/publication-targets')
  await list()
  if (['testing','generating'].includes(data.status)) {
    function poll() {
      if (page.value!=='repair' || task.value?.task_id!==id) return
      if (busy.value) timer=window.setTimeout(poll,600)
      else act('刷新中', () => openTask(id))
    }
    timer=window.setTimeout(poll,1600)
  }
}
async function latestVersion() {
  const repo = await api.register({root_key:snapshot.root_key, relative_path:snapshot.relative_path, ref:'HEAD'},crypto.randomUUID())
  if (repo.revision === snapshot.revision) {
    await progress()
    return
  }
  if (!repo.modules.some(m=>m.path === scope.module)) {
    leaveFor('version')
    return
  }
  const ticket = await api.freeze(repo.repo_id,{module:scope.module, profile:repo.suggested_profile},crypto.randomUUID())
  emit('prepared', await api.preview(ticket.index_id), {
    issue:issue.value, expected:expected.value || defaultExpected, stack:'',
  })
}
async function prepare() {
  const poll = window.setInterval(() => progress().catch(() => {}), 1500)
  try { await post(index+'/prepare', {}) }
  finally { clearInterval(poll); await progress() }
}
const redirect = ref<Hit>()
const alternatives = ref<Hit[]>([])
async function relocate() {
  const current = task.value!
  const result = await discoverRepo(scope.repo_id,current.issue)
  if (!result.matches.length) throw new Error('暂未找到相关函数。请补充触发问题的操作、输入或实际输出。')
  reset()
  issue.value=current.issue
  expected.value=current.expected
  stack.value=''
  redirect.value=result.matches[0]
  alternatives.value=result.matches.slice(1)
  modal.value?.scrollTo(0,0)
}
async function switchScope() {
  const hit=redirect.value!
  if (inModule(hit.path,scope.module)) {
    stack.value=hit.path+':'+hit.line
    await create(true)
    return
  }
  const ticket=await api.freeze(scope.repo_id,{module:hit.module,profile:scope.profile},crypto.randomUUID())
  emit('prepared',await api.preview(ticket.index_id),{issue:issue.value,expected:expected.value || defaultExpected,stack:hit.path+':'+hit.line})
}
async function create(keepScope=false) {
  if (!keepScope && !stack.value.trim()) {
    const {matches}=await discoverRepo(scope.repo_id,issue.value)
    redirect.value=outsideHit(matches,scope.module)
    if (redirect.value) { alternatives.value=matches.slice(1); return }
    const best=matches[0]
    if (best && inModule(best.path,scope.module) && best.score>=10) stack.value=best.path+':'+best.line
  }
  const row = await post<M['TaskReceipt']>('/tasks', { index_id:scope.index_id, issue:issue.value, expected:expected.value.trim() || defaultExpected, stack:stack.value })
  await openTask(row.task_id)
  modal.value?.scrollTo(0, 0)
}
async function generate() {
  const t = task.value!
  await post('/tasks/'+t.task_id+'/attempts', { version:t.version, candidate_id:selected.value,
    ...(latest.value ? { previous_attempt_id:latest.value, reason:reason.value } : {}),
    ...(manual.value ? { diff:diff.value.endsWith('\n') ? diff.value : diff.value+'\n' } : {}) })
  await openTask(t.task_id)
  modal.value?.scrollTo(0, 0)
}
async function testPatch() {
  await post('/attempts/'+latest.value+'/runs', { patch_id:attempt.value!.patch_id, profile:scope.profile })
  await openTask(task.value!.task_id)
}
async function cancel() {
  const t = task.value!
  const why = window.prompt('取消原因')
  if (!why?.trim()) return
  await post('/tasks/'+t.task_id+'/cancel', { version:t.version, reason:why })
  await openTask(t.task_id)
}
async function publish() {
  const t = task.value!
  await post('/attempts/'+latest.value+'/pull-requests', { patch_id:attempt.value!.patch_id, run_id:run.value!.run_id,
    target:target.value, confirmed:approved.value, base_revision:snapshot.revision, version:t.version })
  await openTask(t.task_id)
}
async function exportSuite() {
  const t = task.value!
  const suite = await post<M['SuiteReceipt']>('/suites', { name:'单模块验收 '+t.task_id.slice(0,8), repo_id:scope.repo_id,
    cases:[{ case_id:t.task_id, task_id:t.task_id, truth_ref:truth.value || t.task_id, source_type:source.value }] })
  await openTask(t.task_id)
  await loadReport(suite.suite_id)
}
async function loadReport(id: string) {
  report.value = await send<M['SuiteReport']>('/reports/'+id)
}
function show(draft?: { issue: string; expected: string; stack: string }) {
  if (draft && !busy.value) {
    reset()
    issue.value = draft.issue
    expected.value = draft.expected === defaultExpected ? '' : draft.expected
    stack.value = draft.stack
  }
  page.value = 'repair'
  modal.value?.scrollTo(0, 0)
  act('读取中', async () => { await progress(); await list(); if (task.value) await openTask(task.value.task_id) })
}
async function downloadReport(format: 'md' | 'json') {
  const id = report.value!.suite_id
  await connect()
  const link = document.createElement('a')
  link.href = '/api/v1/reports/' + id + '?format=' + format
  link.download = 'report-' + id + '.' + format
  link.click()
}
async function downloadTask() {
  // 复查用摘要只导出编号、位置和检查结论，省略源代码、问题正文与操作者。
  const t = task.value!
  const rounds = []
  for (const entry of t.attempts) {
    const a = await send<M['AttemptDetail']>('/attempts/'+entry.attempt_id)
    const runs = await Promise.all(a.runs.map(id => send<M['RunDetail']>('/runs/'+id)))
    rounds.push({ ...entry, patch_id:a.patch_id, checks:a.checks, impact:a.impact, rollback:a.rollback, runs })
  }
  const summary = { task_id:t.task_id, status:t.status, version:t.version, created_at:t.created_at,
    revision:snapshot.revision, baseline:scope.baseline_id, candidates:t.candidates.map(c=>[c.symbol,c.path,c.line]),
    rounds, publication:t.publication, suites:t.suites }
  const url = URL.createObjectURL(new Blob([JSON.stringify(summary,null,2)],{type:'application/json'}))
  const link = document.createElement('a')
  link.href=url
  link.download='task-'+t.task_id+'.json'
  link.click()
  window.setTimeout(()=>URL.revokeObjectURL(url),1000)
}
function stop() { window.clearTimeout(timer) }
defineExpose({ show })
onBeforeUnmount(() => window.clearTimeout(timer))
</script>

<template>
  <div v-show="page==='repair'" ref="modal" role="region"  class="repair" aria-label="单模块修复" >
    <header><strong>修复任务</strong>
      <ol v-if="canWrite && task?.status !== 'cancelled'" aria-label="修复进度">
        <li v-for="(name,i) in steps" :key="name" :aria-current="step === i ? 'step' : undefined">
          <span>{{ i + 1 }}</span>{{ name }}
        </li>
      </ol>
      <UiButton size="small" @click="stop(); page='source'">返回源码</UiButton></header>
    <p v-if="error && (task || !canWrite || scope.auto_profile || scope.test_problem || scope.status !== 'failed')" class="feedback" role="alert">{{ error }}</p><p v-if="busy" role="status">{{ busy }}</p>
    <p v-if="generated">测试来源 · 平台自动生成。修复前后使用同一组用例，报告和草稿 PR 会标注来源。</p>
    <fieldset :disabled="!!busy">
      <aside>
        <UiButton v-if="canWrite" @click="newTask">新建任务</UiButton>
        <div class="history-title">
          <h3>{{ deleted ? '已删除' : '历史任务' }} · {{ history.length }}</h3>
          <button v-if="canWrite" @click="act('读取历史', () => list(!deleted))">{{ deleted ? '返回历史' : '已删除' }}</button>
        </div>
        <input v-if="history.length > 3 || filter" v-model="filter" aria-label="搜索历史任务" placeholder="搜索问题或状态" />
        <p v-if="!visible.length">{{ history.length ? '没有匹配的任务' : deleted ? '暂无已删除任务' : '创建的任务会保存在这里。' }}</p>
        <div v-for="h in visible" :key="h.task_id" class="history-item">
          <button class="record-link" :aria-current="h.task_id===task?.task_id" :disabled="deleted"
            @click="act('读取任务',()=>openTask(h.task_id))">{{ h.issue }}<small>{{ states[h.status] }} · {{ h.created_at.slice(0,10) }}</small></button>
          <button v-if="canWrite" class="history-action" :class="{restore:deleted}" :disabled="!deleted && processing(h)"
            :title="processing(h) ? '任务处理中，请等待结束' : (deleted ? '恢复任务' : '删除任务')"
            :aria-label="(deleted ? '恢复任务 ' : '删除任务 ') + h.task_id.slice(0,8)" @click="changeHistory(h)">
            <Undo2 v-if="deleted" /><Trash2 v-else />{{ deleted ? '恢复' : '删除' }}
          </button>
        </div>
      </aside>
      <section v-if="!task" key="new">
        <h2 v-if="scope.auto_profile">平台可以自动准备检查</h2>
        <h2 v-else-if="scope.test_problem">可以定位问题，暂时无法验证修复</h2>
        <h2 v-else>{{ scope.status === 'ready' ? '确认要修复的问题' : '先检查代码现状' }}</h2>
        <details><summary>查看模块与版本</summary><code>{{ scope.module }}</code><code>{{ snapshot.revision }}</code></details>
        <p v-if="!canWrite">评测员只读，请选择历史任务查看结果。</p>
        <template v-else-if="scope.auto_profile">
          <p>{{ scope.auto_profile==='auto_checks' ? '未发现项目测试。平台会检查 Python 语法，并为能识别出整数范围的校验函数生成边界用例。辅助结果不计入课程测试通过率。' : '平台会在固定版本中查找离模块最近的测试文件，并自动运行。' }}</p>
          <p>只在临时副本中运行，不改原仓库。会在本机执行代码，请确认仓库可信。</p>
          <UiButton variant="primary" @click="act('正在准备并运行检查',automate)">自动处理并运行检查</UiButton>
        </template>
        <template v-else-if="scope.test_problem">
          <p>{{ snapshot.relative_path }} · {{ snapshot.revision.slice(0, 8) }}</p>
          <p>{{ scope.test_problem }}</p>
          <div class="row">
            <UiButton variant="primary" @click="leaveFor('locate')">继续定位问题</UiButton>
            <UiButton @click="leaveFor('version')">切换仓库版本</UiButton>
            <UiButton @click="leaveFor('configure')">重新检测测试</UiButton>
          </div>
          <details><summary>如何补充测试？</summary>
            <p>将项目已有的测试文件提交到 Git，例如 tests/test_example.py，再切换到新版本。平台会重新检查测试目录。</p>
            <p>如果已有测试，请检查本机运行配置中的 Python 环境和 pytest 路径，更新配置后重启后端，再重新检测。</p>
          </details>
        </template>
        <template v-else-if="scope.status!=='ready'">
          <p v-if="generated">平台会在临时副本中自动生成并运行测试，无需手动编写测试文件。</p>
          <p v-else>运行一次项目自带的测试，记录哪些通过、哪些失败。修复后会再跑一遍，检查问题是否解决。</p>
          <p>测试会在本机执行仓库中的代码，请确认你信任这个仓库。</p>
          <div v-if="scope.status==='failed'" class="baseline-error">
            <strong>修复前测试未完成 · {{ snapshot.relative_path }} / {{ scope.module === '.' ? '根目录' : scope.module }}</strong>
            <p v-if="error" role="alert">{{ error }}</p>
            <p v-for="e in scope.errors" v-show="!error || !error.includes(e)" :key="e">{{ e }}</p>
            <p v-if="scope.current_head">当前使用 {{ snapshot.revision.slice(0,8) }}，本地最新版本为 {{ scope.current_head.slice(0,8) }}。切换后保留问题描述和旧记录。</p>
            <div class="row">
              <UiButton v-if="scope.current_head" variant="primary" @click="act('正在读取本地最新版本',latestVersion)">切换到最新版本</UiButton>
              <UiButton v-else @click="leaveFor('version')">切换仓库版本</UiButton>
              <UiButton @click="leaveFor('locate')">继续定位问题</UiButton>
              <UiButton @click="leaveFor('configure')">重新检测测试</UiButton>
            </div>
          </div>
          <div class="row">
            <UiButton :variant="scope.current_head?'secondary':'primary'" :disabled="scope.status==='building'" @click="act('正在分析源码并运行修复前测试',prepare)">{{ scope.current_head ? '重试旧版本' : '运行修复前测试' }}</UiButton>
            <UiButton @click="act('刷新',async()=>{await progress()})">刷新进度</UiButton>
          </div>
        </template>
        <template v-else>
          <p v-if="generated">平台生成了 {{ scope.nodes?.length }} 项测试，其中 {{ scope.nodes?.filter(n=>n.node_id.includes('::test_syntax[')).length }} 项检查语法，其余根据函数说明检查边界或示例。</p>
          <p v-else>已记录修复前的测试结果。可直接沿用问题描述继续修复。</p>
          <p>通过 {{ scope.nodes?.filter(n=>n.outcome==='passed').length }} 项 · 失败 {{ scope.nodes?.filter(n=>['failed','error'].includes(n.outcome)).length }} 项</p>
          <details v-if="scope.nodes?.some(n=>['failed','error'].includes(n.outcome))"><summary>查看失败记录或选一条填写问题</summary>
          <div v-for="n in scope.nodes?.filter(n=>['failed','error'].includes(n.outcome))" :key="n.node_id">
            <code>{{ n.node_id }}</code>
            <p v-if="scope.failure_hints?.[n.node_id]">检查中涉及的函数 · {{ scope.failure_hints[n.node_id].join('、') }}</p>
            <UiButton @click="useFailure(n.node_id)">用这条失败记录填写问题</UiButton>
          </div>
          </details>
          <details><summary>修复前测试 · {{ scope.nodes?.length }} 项</summary>
            <code v-for="n in scope.nodes" :key="n.node_id">{{ states[n.outcome] || n.outcome }} · {{ n.node_id }}</code>
          </details>
          <div class="delivery" v-if="redirect">
            <strong>全仓库推荐 · {{ redirect.name }}</strong><p>{{ redirect.path }} · 第 {{ redirect.line }} 行 · {{ redirect.evidence }}</p>
            <UiButton variant="primary" @click="act('切换分析范围',switchScope)">按推荐位置继续</UiButton>
            <UiButton @click="act('本地检索中',()=>create(true))">仍在当前目录查找</UiButton>
            <details v-if="alternatives.length">
              <summary>查看其他可能位置</summary>
              <p v-for="hit in alternatives" :key="hit.path+hit.line">
                <UiButton @click="redirect=hit; act('切换分析范围',switchScope)">{{ hit.name }} · {{ hit.path }} · {{ hit.line }}</UiButton>
                {{ hit.evidence }}
              </p>
            </details>
          </div>
          <label>问题描述<textarea v-model="issue" @input="redirect=undefined; if (/^[^\n]+\.py:\d+$/.test(stack)) stack=''" maxlength="4000" placeholder="实际现象、触发条件和复现步骤" /></label>
          <label>预期结果（选填）<textarea placeholder="如果问题中已说明，可留空" v-model="expected" maxlength="1500" /></label>
          <details><summary>定位位置或报错信息（选填）</summary><textarea v-model="stack" aria-label="报错信息" placeholder="粘贴已去除敏感信息的报错内容" /></details>
          <UiButton variant="primary" :disabled="!issue.trim()" @click="act('本地检索中',create)">查找相关函数</UiButton>
        </template>
      </section>
      <section v-else :key="task.task_id+task.status">
        <div class="task-heading">
          <h2>{{ attempt?.local_applied ? '已写入本地仓库' : canRecheck ? '临时副本检查未完成' : !current && attempt ? '查看历史轮次' : run && task.status==='failed' ? '本轮验证未通过' : latest && !attempt?.diff && task.status==='failed' ? '本轮未生成补丁' : available && !latest && canWrite ? '已推荐修复位置' : states[task.status] }}</h2>
          <details class="more">
            <summary>任务管理</summary>
            <div>
              <UiButton size="small" @click="act('刷新中',()=>openTask(task!.task_id))">刷新任务</UiButton>
              <UiButton size="small" @click="act('导出中',downloadTask)">导出任务摘要</UiButton>
              <UiButton v-if="canWrite && !['cancelled','published'].includes(task.status)" size="small" @click="act('取消中',cancel)">取消任务</UiButton>
            </div>
          </details>
        </div>
        <dl class="problem">
          <dt>遇到的问题</dt><dd>{{ task.issue }}</dd>
          <dt>希望的结果</dt><dd>{{ task.expected }}</dd>
        </dl>
        <UiButton v-if="canWrite && ['failed','interrupted','awaiting_target','rejected'].includes(task.status)" @click="act('正在重新查找相关代码',relocate)">带着原问题重新全仓库定位</UiButton>
        <template v-if="canRecheck">
          <p>补丁已保存，测试尚未开始。可以重新检查同一份改动，无需再次调用 AI，也不占用新的修复轮次。</p>
          <UiButton v-if="canWrite" variant="primary" @click="act('正在新副本中重新检查原补丁',recheck)">重新检查原补丁</UiButton>
        </template>
        <p v-else-if="!current && attempt">当前查看的是历史方案，请选择最后一轮继续处理。</p>
        <p v-else-if="task.attempts.length===3 && ['failed','rejected','interrupted'].includes(task.status)">三轮修复均已结束，请查看失败原因后新建任务。</p>
        <p v-else-if="task.status==='validated'">请核对红色删除行和绿色新增行。确认后将在独立副本中运行测试。</p>
        <p v-else-if="generated && task.status==='review'">自动测试已完成，请核对实际行为后决定是否应用。</p>
        <p v-else-if="task.status==='review' && !attempt?.local_applied">测试已完成，请确认是否将改动写入本地文件。</p>
        <div class="row"><UiButton v-for="(a,i) in task.attempts" :key="a.attempt_id" size="small"
          :variant="a.attempt_id===attempt?.attempt_id?'primary':'secondary'"
          @click="act('读取差异',()=>loadAttempt(a.attempt_id))">第 {{ i+1 }} 轮 · {{ a.attempt_id===attempt?.attempt_id && blockedByGit ? '检查中断' : states[a.status] }}</UiButton></div>
        <template v-if="attempt">
          <nav class="tabs" aria-label="本轮详情">
            <button v-for="(label,key) in {diff:'代码改动',impact:'影响与撤销',results:'测试结果',logs:'操作记录'}"
              :key="key" :class="{active:tab===key}" :disabled="key==='results'&&!run" @click="tab=key; confirming=false; approved=false">{{ label }}</button>
          </nav>
          <div v-show="tab==='diff'">

          <pre v-if="attempt.diff"><span v-for="(line,i) in attempt.diff.split('\n')" :key="i"
            :class="{ plus:line.startsWith('+'), minus:line.startsWith('-') }">{{ line+'\n' }}</span></pre>
          <p v-for="c in attempt.checks.filter(c=>!c.passed)" :key="c.name" role="alert">{{ c.message }} {{ c.path }}{{ c.line ? ' · 第 '+c.line+' 行' : '' }}</p>
          <details><summary>校验明细 · {{ attempt.checks.length }} 项</summary>
            <p v-for="c in attempt.checks" :key="c.name">{{ c.name }} · {{ c.message }}</p></details>
          </div>
          <div v-show="tab==='impact'"><h3>影响范围与撤销方法</h3><code v-for="item in attempt.impact" :key="item">{{ item }}</code><p>{{ attempt.rollback }}</p></div>
          <UiButton v-if="canWrite && current && task.status==='validated'" variant="primary" @click="act('启动隔离验证',testPatch)">确认差异并运行测试</UiButton>
        </template>
        <div v-if="run" v-show="tab==='results'">
          <div v-if="attempt && canWrite && current && (task.status==='review' || attempt.local_applied) && run.status==='finished' && run.total>0 && !run.blockers?.length && run.passed===run.total" class="delivery">
            <strong>{{ attempt.local_applied ? '已写入本机工作区 · 未自动提交' : '本地文件尚未修改' }}</strong>
            <p>{{ snapshot.relative_path }} / {{ task.candidates.find(c=>attempt?.impact?.[0]?.startsWith(c.path+':'))?.path || attempt.impact?.[0] }}</p>
            <p v-if="generated">测试由平台生成，未覆盖的场景需要人工核对。</p>
            <UiButton v-if="!confirming" variant="primary" @click="confirming=true">{{ attempt.local_applied?'撤销本地修改':'应用到本地仓库' }}</UiButton>
            <div v-else class="row">
              <UiButton variant="primary" @click="act('核对文件并更新本地工作区',localEdit)">{{ attempt.local_applied?'确认撤销':'确认写入文件' }}</UiButton>
              <UiButton @click="confirming=false">取消</UiButton>
            </div>
            <p v-if="attempt.local_applied">源码页展示固定提交。请在本地编辑器中查看最新文件。</p>
          </div>
          <TestFeedback :key="run.run_id" :run="run" :diff="attempt?.diff" :generated="generated"/>
          <template v-if="Object.keys(targets).length && canWrite && current && task.status==='review' && !task.publication && run.status==='finished' && run.total>0 && !run.blockers?.length && run.passed===run.total">
            <h3>可选 · 提交到 GitHub</h3>
            <label>课程仓库与目标分支<select v-model="target" @change="approved=false">
              <option value="">选择已授权目标</option>
              <option v-for="(destination,key) in targets" :key="key" :value="key">{{ key }} · {{ destination }}</option>
            </select></label>
            <label><input v-model="approved" type="checkbox" /> 我已核对目标、差异和测试{{ generated ? '，知晓本次仅运行平台生成的测试' : '' }}，授权创建远端分支及草稿 PR</label>
            <UiButton :disabled="!approved||!target" @click="act('正在提交审批',publish)">创建草稿 PR</UiButton>
          </template>
        </div>
        <p v-if="task.publication">发布 · {{ states[task.publication.status] }} {{ task.publication.remote_url }}</p>
        <details v-if="current && tab==='results' && (run || task.suites.length)" :open="!!report">
        <summary>评测报告</summary>
        <p>{{ generated ? '自动测试单独统计，可直接生成报告。样本编号选填。' : '填写评测集里对应的样本编号，保存本次结果并生成报告。' }}</p>
        <div v-if="canWrite" class="row"><select v-model="source" aria-label="样本类型"><option value="historical">真实缺陷</option><option value="seeded">人工植入</option></select>
          <input v-model="truth" placeholder="样本编号，例如 alpha" /><UiButton :disabled="!truth && !generated" @click="act('冻结评测集',exportSuite)">生成评测报告</UiButton></div>
        <UiButton v-for="id in task.suites" :key="id" size="small" @click="act('读取报告',()=>loadReport(id))">{{ id }}</UiButton>
        <article v-if="report"><strong>{{ report.completed }}/{{ report.total_cases }} 例完成 · 测试通过 {{ report.passed }}/{{ report.total }}</strong>
          <p v-for="(m,name) in report.metrics" :key="name">
            {{ metricNames[name] || name }}
            <strong v-if="m.value != null">
              {{ name === 'mean_resolution_time_ms' ? (m.value / 1000).toFixed(1) + ' 秒' : (m.value * 100).toFixed(1) + '%' }}
              <span v-if="name !== 'mean_resolution_time_ms'">（{{ m.numerator }}/{{ m.denominator }}）</span>
            </strong>
            <small v-if="m.reason">{{ m.reason }}</small>
          </p>
          <p v-for="e in report.exceptions" :key="e">{{ e }}</p>
          <UiButton size="small" @click="act('导出中', () => downloadReport('md'))">下载 Markdown</UiButton>
          <UiButton size="small" @click="act('导出中', () => downloadReport('json'))">下载 JSON</UiButton></article>
        </details>
        <details v-if="tab==='logs'" open><summary>任务编号与操作记录</summary><code>{{ task.task_id }} · 版本 {{ task.version }}</code><code v-for="e in task.events" :key="e">{{ e }}</code></details>
        <details v-if="canWrite && available" :key="latest || 'first'" :open="!latest" class="retry-form">
          <summary v-show="latest">调整方案并重试 · 剩余 {{ 3-task.attempts.length }} 轮</summary>
          <p>{{ latest ? '先核对目标函数和原有规则，再说明需要修正的行为。' : '已选中首个候选，可直接生成修复方案，也可以换一个位置。' }}</p>
          <div v-for="(c,i) in task.candidates" :key="c.id" class="candidate">
            <label>
              <input v-model="selected" type="radio" name="function" :value="c.id" />
              <strong>{{ c.symbol.split('.').at(-1) }}</strong>
              <span v-if="!i" class="recommend">优先检查</span>
              <span class="location">{{ c.path.split('/').at(-1) }} · 第 {{ c.line }} 行</span>
            </label>
            <div v-if="selected === c.id" class="explanation">
              <span>{{ explain(c) }}</span>
              <details>
                <summary>查看代码和调用位置</summary>
                <code>{{ c.symbol }}</code>
                <pre>{{ c.reason.split('\n').slice(1).join('\n') }}</pre>
                <p>{{ c.reason.split('\n')[0].replace('hybrid','综合检索').replace('bm25','关键词检索').replace('词项','关键词排名').replace('语义','语义排名') }}</p>
                <code v-for="caller in c.callers" :key="caller">{{ caller }}</code>
              </details>
            </div>
          </div>
          <label v-if="latest">这次准备怎么调整？<input v-model="reason" maxlength="1000" placeholder="例如保留原来合法的输入，只修复可复现的错误" /></label>
          <div class="generation">
            <UiButton v-if="alphaExample && chosen?.symbol.endsWith('.render_image')" size="small"
              @click="manual=true; diff=examplePatch">载入示例补丁（无需 AI）</UiButton>
            <label><input v-model="manual" type="checkbox" /> 我已有补丁，手动粘贴</label>
            <textarea v-if="manual" v-model="diff" aria-label="统一差异" placeholder="粘贴 Git 生成的差异文本（unified diff）" rows="8" spellcheck="false" />
            <p v-else>将把问题、预期结果、失败测试名、上一轮新增失败的测试名、重试原因和所选函数源码发给配置的 AI 模型。生成后先预览，原仓库保持不变。</p>
            <UiButton variant="primary" :disabled="!chosen || (!!latest && !reason.trim()) || (manual && !diff.trim())"
              @click="act('正在生成并检查修改方案',generate)">{{ manual ? '检查补丁' : '生成修复方案' }}</UiButton>
          </div>
        </details>
      </section>
    </fieldset>
  </div>
</template>

<style scoped>
.baseline-error {margin:16px 0;padding:16px;border:1px solid var(--line);border-left:4px solid var(--warning);border-radius:12px;overflow-wrap:anywhere}
.baseline-error .row {gap:10px;flex-wrap:wrap}

.repair { margin:auto; width:min(1050px,96vw); height:88dvh; padding:0 22px 22px; color:var(--text); background:var(--surface); border:1px solid var(--control-line); border-radius:14px; overflow-wrap:anywhere; font-size:14px; }
.repair::backdrop { background:rgb(30 45 70 / 22%) }
.feedback { position:sticky; top:62px; z-index:2; background:var(--surface) !important; border:1px solid #d65d4b }
header,.row { display:flex; gap:10px; flex-wrap:wrap; align-items:center; padding:12px 0 }
header { justify-content:space-between; position:sticky; top:0; background:var(--surface); border-bottom:1px solid var(--line); z-index:1 }
fieldset { display:grid; grid-template-columns:220px minmax(0,1fr); gap:24px; border:none; margin:16px 0; padding:0; min-width:0 }
section,aside { min-width:0 }
h3 { font-size:15px; margin:18px 0 10px }
label,code,small { display:block; margin:8px 0 }
p,code,small { color:var(--secondary); line-height:1.65; margin:8px 0 }
input:not([type]),textarea,select { color:inherit; background:var(--input); border:1px solid var(--control-line); padding:9px; border-radius:6px; max-width:100% }
textarea { width:100%; display:block; margin:6px 0; resize:vertical }
.record-link,.candidate,article { display:block; padding:12px; width:100%; text-align:left; border:1px solid var(--line); border-radius:8px; margin-bottom:8px; background:transparent; color:inherit; cursor:pointer; overflow-wrap:anywhere }
.record-link[aria-current=true],.candidate:has(:checked) { border-color:var(--accent); background:var(--hover) }
a,summary { cursor:pointer; color:var(--accent) }
pre { background:var(--input); padding:12px; overflow:auto; font:13px/1.65 monospace; max-height:320px; white-space:pre-wrap }
.plus { background:#30ac6533 }
.minus,[role=alert] { background:#f65b4530 }
[role=alert] { padding:10px; border-radius:6px }
@media(max-width:720px) { fieldset { display:block } aside { max-height:155px; overflow:auto } }
aside { padding: 16px; background: var(--canvas); border-radius: 16px; }
section { padding: 10px 0 24px; }
header strong { font-size: 18px; }
textarea, input, select { font: inherit; }
pre { border-radius: 10px; }

ol, li, .task-heading, .candidate label, .generation { display:flex; align-items:center; gap:10px; }
ol { list-style:none; padding:0; margin:0; gap:24px; }
li { color:var(--muted); font-size:13px; }
li span { display:grid; place-items:center; border-radius:50%; width:23px; height:23px; background:var(--raised); }
li[aria-current] { color:var(--accent); font-weight:600; }
li[aria-current] span { color:white; background:var(--accent); }
section { padding:10px 6px 28px; }
.task-heading { justify-content:space-between; }
h2 { font-size:22px; letter-spacing:-.02em; }
.problem { display:grid; grid-template-columns:auto 1fr; gap:7px 18px; margin:18px 0; line-height:1.65; }
dt, .location { color:var(--muted); }
summary { padding:6px 0; width:fit-content; }
.more { position:relative; }
.more div { position:absolute; right:0; padding:10px; background:white; box-shadow:0 6px 28px #16294721; border:1px solid var(--line); border-radius:12px; display:grid; gap:6px; }
.candidate { border-radius:13px; padding:0; margin:10px 0; }
.candidate label { padding:14px 16px; margin:0; cursor:pointer; }
.candidate input { margin:0; width:16px; height:16px; accent-color:var(--accent); }
.candidate strong { font:600 15px var(--mono); }
.candidate:has(:checked) { background:#f4f9ff; }
.location { margin-left:auto; font-size:13px; }
.recommend { color:var(--accent); font-size:12px; }
.explanation { padding:0 16px 8px 42px; color:var(--secondary); cursor:auto; }
.explanation summary { font-size:13px; }
.generation { flex-wrap:wrap; justify-content:space-between; margin:18px 0; padding:0 0 18px; border-bottom:1px solid var(--line); }
.generation label { flex-basis:100%; margin:0; color:var(--secondary); cursor:pointer; }
.generation p { flex:1; font-size:13px; margin:0; max-width:495px; }
.generation .primary { min-height:44px; padding:0 22px; font-size:15px; border-radius:22px; }
.record-link { background:white; line-height:1.55; }
.history-title { display:flex; align-items:center; justify-content:space-between; gap:6px; }
.history-title button { color:var(--accent); font-size:13px; }
.history-item { position:relative; margin-bottom:10px; }
.history-item .record-link { margin:0; padding-bottom:38px; }
.history-item .record-link:disabled { opacity:1; cursor:default; }
.record-link small { margin-bottom:0; }
.history-action { position:absolute; bottom:4px; right:8px; display:flex; align-items:center;
  gap:4px; padding:6px 8px; border-radius:6px; font-size:13px; color:#aa3838; }
.history-action svg { width:15px; height:15px; }
.history-action:hover:enabled { background:#ffe6e6; }
.history-action.restore { color:#075cae; }
.history-action.restore:hover { background:#e7f2ff; }
aside input { margin-bottom:12px; }
.retry { color:var(--warning); }

.repair {width:100%;height:calc(100dvh - 64px);max-height:none;box-sizing:border-box;margin:0 auto;border:none;border-radius:0;box-shadow:none;padding:0 max(32px,calc((100vw - 1280px)/2));background:white;color:var(--text)}
.repair {display:flex;flex-direction:column;overflow:hidden}
fieldset {flex:1;min-height:0;overflow:hidden;margin-bottom:0;grid-template-columns:245px minmax(0,1fr)}
aside,section {overflow:auto;min-height:0;scrollbar-gutter:stable}
section {padding:16px 24px 32px}
pre {max-height:none;overflow-wrap:anywhere}
aside {background:#f3f6fa}
.record-link {background:white;border:none;padding:15px;border-radius:12px}
.candidate {padding:16px;border-radius:14px}
.feedback {max-height:100px;overflow:auto}
.tabs {display:flex;gap:6px;position:sticky;top:0;background:white;z-index:2;padding:10px 0;border-bottom:1px solid var(--line)}
.tabs button {padding:9px 17px;border-radius:18px;color:#506078}
.tabs button.active {background:#e7f2ff;color:#0066ce;font-weight:600}
.delivery {padding:18px;background:#f1f7ff;border-radius:14px;margin:16px 0}
.delivery strong {display:block;margin-bottom:8px}

.retry-form>summary {cursor:pointer;padding:14px 18px;background:#edf5ff;color:#075cae;border-radius:12px;font-weight:600}
.retry-form{margin-top:16px}
</style>
