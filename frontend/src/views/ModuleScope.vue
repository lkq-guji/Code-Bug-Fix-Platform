<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowRight, Check, ChevronRight, Folder, FolderOpen, GitBranch, GitCommitHorizontal } from '@lucide/vue'
import {defaultExpected, discoverRepo, messageOf, type Repository, type Workspace } from '../api/workspace'
import CopyButton from '../components/CopyButton.vue'
import FilterField from '../components/FilterField.vue'
import UiButton from '../components/UiButton.vue'
import UiNotice from '../components/UiNotice.vue'

// 目录候选、文件数和建议测试配置均来自登记过的固定快照。
const props = defineProps<{
  repo: Repository
  profiles: Workspace['profiles']
  initialModule: string
  canWrite: boolean
  busy: boolean
}>()
const emit = defineEmits<{ freeze: [module: string, profile: string, issue?:string, stack?:string, expected?:string] }>()
const term = ref('')
const issue = ref('')
const searching = ref(false)
const failure = ref('')
const results = ref<Awaited<ReturnType<typeof discoverRepo>>>()
async function search() {
  searching.value=true
  failure.value=''
  results.value=undefined
  try { results.value=await discoverRepo(props.repo.repo_id,issue.value) }
  catch(e){failure.value=messageOf(e)}
  finally{searching.value=false}
}
const modulePath = ref(props.initialModule)
const profile = ref(props.repo.suggested_profile)
const testProblem = computed(() => {
  if (props.profiles.auto_checks && (!props.repo.test_entries[profile.value] || props.repo.test_problems[profile.value])) {
    return props.repo.test_count ? '平台可以自动查找测试入口。' : '平台会自动生成测试，在临时副本运行。'
  }
  if (props.repo.test_entries[profile.value]) return props.repo.test_problems[profile.value]
  return props.repo.test_count
    ? '找到了测试文件，但本机没有匹配的测试入口。可以先定位问题。'
    : '这个版本没有找到 pytest 测试文件。可以先定位问题，验证修复时需选择含测试的提交。'
})
const options = ref<HTMLDivElement>()
const selected = computed(() => props.repo.modules.find(item => item.path === modulePath.value))
const filtered = computed(() => {
  const query = term.value.trim().toLowerCase()
  return props.repo.modules.filter(item => item.path.toLowerCase().includes(query))
})

// 预选目录可能位于长列表中间，只滚动列表本身，不挪动确认区。
function revealSelection() {
  const list = options.value
  const item = list?.querySelector<HTMLElement>('button[aria-pressed="true"]')
  if (list && item) list.scrollTop = item.offsetTop - (list.clientHeight - item.offsetHeight) / 2
}
// 窗口变窄或清除关键词时，重新定位已选中项，不改变当前选择。
const resize = new ResizeObserver(revealSelection)
onMounted(() => { if (options.value) resize.observe(options.value) })
onBeforeUnmount(() => resize.disconnect())
watch(term, value => {
  if (!value) revealSelection()
}, { flush: 'post' })

/** 筛选不改变选择，提交时再次检查快照中确实存在该模块。 */
function submit() {
  if (props.canWrite && !props.busy && selected.value) emit('freeze', selected.value.path, profile.value)
}
</script>

<template>
  <UiNotice v-if="repo.initialized">已创建本地 Git 版本 {{ repo.revision.slice(0, 8) }}，包含 {{ repo.file_count }} 个文件。未上传到远端。{{ repo.dirty ? '未纳入的文件仍保留在原目录。' : '' }}</UiNotice>
  <UiNotice v-else-if="repo.dirty" tone="warning">工作区有未提交改动或未跟踪文件，预览仅包含已提交的版本。</UiNotice>
  <section v-if="canWrite" class="repo-search surface">
    <h2>遇到了什么问题？</h2>
    <p>直接说发生了什么，最好带上输入和想要的结果。系统会跨目录查找相关代码，无需知道文件名或函数名。</p>
    <form @submit.prevent="search">
      <input v-model.trim="issue" maxlength="4000" :disabled="searching" @input="results=undefined" placeholder="描述现象或输入函数名，例如半透明图片导出 JPEG 后丢失透明度" aria-label="全仓库问题描述"/>
      <UiButton type="submit" variant="primary" :busy="searching" :disabled="!issue">全仓库定位</UiButton>
    </form>
    <p v-if="failure" role="alert">{{ failure }}</p>
    <template v-if="results">
      <p>只读分析了 {{ results.scanned }} 个 Python 文件 · 跳过 {{ results.skipped }} 个
        {{ results.matches.length?' · 点击候选可先查看源码':' · 暂未找到匹配，试试输入操作步骤、实际结果或原始报错' }}</p>
      <div v-if="results.matches[0]" class="suggestion">
        <span>建议先检查 {{ results.matches[0].path }} · 第 {{ results.matches[0].line }} 行</span>
        <UiButton variant="primary" :disabled="busy" @click="emit('freeze',results.matches[0].module,profile,issue,results.matches[0].path+':'+results.matches[0].line,defaultExpected)">按推荐位置开始修复</UiButton>
      </div>
      <button v-for="hit in results.matches" :key="hit.path+hit.line" class="hit" :disabled="busy"
        @click="emit('freeze',hit.module,profile,issue,hit.path+':'+hit.line)">
        <strong>{{ hit.name }}</strong><span>{{ hit.path }} · {{ hit.line }}</span>
        <small>{{ hit.exact?'函数名匹配':hit.evidence }}</small><ArrowRight/>
      </button>
    </template>
    <p v-else>不知道具体问题？从下方选择目录，直接阅读代码或运行测试。</p>
  </section>
  <details :open="!results" class="manual">
    <summary>手动选择目录、阅读源码或运行测试</summary>
  <div class="scope-surface surface">
    <div class="snapshot-summary">
      <div class="repo-identity">
        <strong><span>{{ repo.root_key }} / </span>{{ repo.relative_path }}</strong>
        <span class="line"><GitBranch />{{ repo.branch || '分离 HEAD' }}</span>
      </div>
      <div class="commit-ref"><GitCommitHorizontal /><code>{{ repo.revision }}</code>
        <CopyButton :value="repo.revision" label="复制完整提交号" />
      </div>
      <div class="totals">
        <span><b>{{ repo.file_count }}</b> 个文件条目</span>
        <span><b>{{ repo.test_count }}</b> 个测试文件</span>
      </div>
    </div>

    <div class="choose-grid">
      <section class="choose-list">
        <div class="choose-tools">
          <h2>源码目录 <span class="count">{{ filtered.length }}</span></h2>
          <FilterField v-model="term" label="筛选模块" placeholder="按目录路径筛选" />
        </div>
        <div class="col-labels"><span>模块路径</span><span>.py 文件数</span></div>
        <div ref="options" class="options">
          <button v-for="item in filtered" :key="item.path" :disabled="!canWrite || busy"
            :aria-pressed="item.path === modulePath" :title="item.path" @click="modulePath = item.path">
            <FolderOpen v-if="item.path === modulePath" /><Folder v-else />
            <code>{{ item.path === '.' ? '根目录文件' : item.path }}</code>
            <span class="file-total">{{ item.count }}</span>
            <Check v-if="item.path === modulePath" class="check-mark" />
          </button>
          <div v-if="!filtered.length" class="empty">
            {{ term ? '没有匹配的目录' : '该提交没有可选的 Python 生产源码目录。请返回并选择含已提交 .py 业务文件的项目或版本。' }}
            <UiButton v-if="term" size="small" @click="term = ''">清除筛选</UiButton>
          </div>
        </div>
      </section>

      <form class="selection" @submit.prevent="submit">
        <h2>范围确认</h2>
        <div class="selected-module">
          <div class="property">选定模块</div>
          <code class="chosen">{{ modulePath === '.' ? '根目录文件' : modulePath || '请先选择一个源码目录' }}</code>
          <p v-if="selected" class="selected-count">{{ selected.count }} 个候选源文件</p>
        </div>
        <label v-if="Object.keys(repo.test_entries).length" class="field">用于验证修复的测试
          <select v-model="profile" :disabled="!canWrite || busy">
            <option v-for="(_, key) in repo.test_entries" :key="key" :value="key" :disabled="!!repo.test_problems[key]">
              {{ profiles[key] }}{{ repo.test_problems[key] ? '（未配置）' : '' }}
            </option>
          </select>
          <small>{{ repo.test_entries[profile] }}</small>
        </label>
        <UiNotice v-if="testProblem" tone="warning">{{ testProblem }}</UiNotice>
        <details v-if="repo.test_dirs.length" class="test-dirs">
          <summary><ChevronRight />测试目录 <span class="count">{{ repo.test_dirs.length }}</span></summary>
          <code v-for="item in repo.test_dirs" :key="item">{{ item }}</code>
        </details>
        <div class="selection-actions">
          <p>{{ canWrite ? '下一步查看文件职责和函数调用关系。只分析所选目录，不执行代码。' : '当前账户只能查看已登记的快照和模块。' }}</p>
          <UiButton v-if="canWrite" variant="primary" type="submit" :disabled="!selected || busy">
            确认分析范围<ArrowRight />
          </UiButton>
        </div>
      </form>
    </div>
  </div>
</details>
</template>

<style scoped>
.manual summary {cursor:pointer;padding:12px 0;font-weight:600}
.suggestion {display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;overflow-wrap:anywhere;margin:18px 0}
.suggestion span {flex:1 1 240px}
.repo-search {margin-bottom:18px;padding:22px 26px}
.repo-search form {display:grid;grid-template-columns:1fr 140px;gap:12px;margin-top:14px}
.repo-search input {height:46px;padding:0 16px;min-width:0;color:inherit;background:transparent;border-radius:12px;border:1px solid #dde4ed;font-size:15px}
.repo-search p {color:var(--secondary);font-size:14px;margin:14px 0 0}
.hit {width:100%;display:grid;grid-template-columns:22% 1fr 24% 24px;align-items:center;text-align:left;padding:14px;gap:8px;border-radius:12px;overflow-wrap:anywhere}
.hit:hover,.hit:first-of-type {background:rgba(35,135,235,.12);color:inherit}
.hit:first-of-type{margin-top:12px}
@media(max-width:720px){
  .repo-search form,.hit{grid-template-columns:1fr}
  .hit svg{display:none}
  .repo-search{padding:16px}
}
</style>
