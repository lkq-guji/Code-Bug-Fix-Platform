<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onMounted, reactive, ref, shallowRef } from 'vue'
import {
  ArrowLeft, ArrowRight, BookMarked, Check, ChevronRight, Clock3, Copy, FileCode2, FolderGit2,
  FolderTree, GitBranch, GitCommitHorizontal, History, Info, Layers3, LockKeyhole, RefreshCw,
  Search, ShieldCheck, TriangleAlert,
} from '@lucide/vue'
import {
  api, messageOf, type Preview, type Registration, type Repository, type Session, type Workspace,
} from '../api/workspace'

// 编辑器与文件树只在真正打开模块后加载，登录及首页不下载 CodeMirror。
const ModulePreview = defineAsyncComponent(() => import('./ModulePreview.vue'))
const props = defineProps<{ session: Session }>()
const canWrite = computed(() => props.session.role === 'maintainer')
const home = shallowRef<Workspace>()
const repo = shallowRef<Repository>()
const tree = shallowRef<Preview>()
const busy = ref('')
const error = ref('')
const term = ref('')
const modulePath = ref('')
const options = ref<HTMLDivElement>()
const profile = ref('')
const copied = ref(false)
const form = reactive<Registration>({
  root_key: props.session.roots[0] || '', relative_path: '', ref: 'HEAD',
})
// 当连接中断时保留原键。只有请求正文或操作发生变化时才申请新键。
let lastRequest = { input: '', key: '' }
/** 操作名中含当前资源标识，避免不同快照共用一次业务请求键。 */
function requestKey(operation: string, body: object) {
  const input = operation + JSON.stringify(body)
  if (lastRequest.input !== input) lastRequest = { input, key: crypto.randomUUID() }
  return lastRequest.key
}

const filtered = computed(() => {
  const search = term.value.trim().toLowerCase()
  return repo.value?.modules.filter(item => item.path.toLowerCase().includes(search)) ?? []
})
const selected = computed(() => repo.value?.modules.find(item => item.path === modulePath.value))

/** 按一次交互锁住入口，错误后保留用户输入。 */
async function run(label: string, action: () => Promise<void>) {
  if (busy.value) return
  error.value = ''
  busy.value = label
  try {
    await action()
  } catch (reason) {
    error.value = messageOf(reason)
  } finally {
    busy.value = ''
  }
}

/** 已登记的快照可以重开。可见范围始终由后端按当前会话重新校验。 */
async function loadHome(restore = false) {
  await run('正在读取本机工作区', async () => {
    home.value = await api.home()
    if (!restore) return
    // 浏览器刷新时恢复标识，重新开启的标签页先选快照。不会缓存源码。
    const saved = sessionStorage.getItem('preview-position')
    if (saved) {
      try {
        const position = JSON.parse(saved)
        if (home.value.scopes.some(s => s.index_id === position.index)) {
          tree.value = await api.preview(position.index)
        }
      } catch {
        sessionStorage.removeItem('preview-position')
        error.value = '上次查看的模块已不可用，请重新选择快照'
      }
    }
  })
}

/** 展示登记结果，真实样本自动选中约定的核心模块，通用仓库由用户选择。 */
function choose(result: Repository, preferred = '') {
  repo.value = result
  term.value = ''
  copied.value = false
  const example = home.value?.sample
  const same = example && result.root_key === example.root_key && result.relative_path === example.relative_path
  const hint = preferred || (same ? example.module : '')
  modulePath.value = result.modules.find(item => item.path === hint)?.path || ''
  profile.value = result.suggested_profile
  // 只调整模块列表的内部滚动条，保留完整的快照信息与页面位置。
  nextTick(() => {
    const list = options.value
    const item = list?.querySelector<HTMLElement>('button[aria-pressed="true"]')
    if (list && item) list.scrollTop = item.offsetTop - (list.clientHeight - item.offsetHeight) / 2
  })
  window.scrollTo(0, 0)
}

/** 示例入口只替换登记参数，提交合法性及授权范围均由后端校验。 */
function register(sample = false) {
  const example = sample ? home.value?.sample : null
  const body: Registration = example
    ? { root_key: example.root_key, relative_path: example.relative_path, ref: example.ref }
    : { ...form }
  return run('正在核对提交和测试目录', async () => {
    const result = await api.register(body, requestKey('register', body))
    lastRequest.input = ''
    choose(result, example?.module)
    home.value = await api.home()
  })
}

/** 只在服务端冻结成功后显示预览。失败重试会得到相同的范围标识。 */
function freeze() {
  const current = repo.value
  if (!current || !selected.value) return
  const body = { module: selected.value.path, profile: profile.value }
  return run('正在核对范围并解析文件', async () => {
    const ticket = await api.freeze(current.repo_id, body, requestKey(current.repo_id, body))
    tree.value = await api.preview(ticket.index_id)
    lastRequest.input = ''
    window.scrollTo(0, 0)
  })
}

/** 最近模块按索引编号重开，始终使用原先冻结的提交。 */
function openScope(id: string) {
  return run('正在读取已登记的模块', async () => {
    tree.value = await api.preview(id)
    window.scrollTo(0, 0)
  })
}

/** 快照入口重新展示可选目录，允许同一提交下设置其他模块。 */
function reopen(id: string) {
  return run('正在读取固定提交', async () => choose(await api.describe(id)))
}

/** 主动返回首页时清除定位记录，并刷新刚登记的快照和模块。 */
function back() {
  sessionStorage.removeItem('preview-position')
  repo.value = undefined
  tree.value = undefined
  loadHome()
}

/** 复制完整的 Git 提交号，供另一台电脑核对同一个版本。 */
async function copyRevision() {
  if (!repo.value) return
  try {
    await navigator.clipboard.writeText(repo.value.revision)
    copied.value = true
    window.setTimeout(() => { copied.value = false }, 1800)
  } catch {
    error.value = '复制受限，可选中完整提交号手动复制'
  }
}

onMounted(() => {
  const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined
  if (navigation?.type !== 'reload') sessionStorage.removeItem('preview-position')
  loadHome(true)
})
</script>

<template>
  <ModulePreview v-if="tree" :tree="tree" @back="back" />
  <main v-else class="workspace-shell">
    <div class="work-title">
      <button v-if="repo" class="icon-btn back" :disabled="!!busy" aria-label="返回仓库" @click="back"><ArrowLeft /></button>
      <div>
        <h1>{{ repo ? '选择模块范围' : '仓库工作台' }}</h1>
        <p>{{ repo ? '核对固定提交和源码目录，确认后即可浏览文件结构。' :
          canWrite ? '登记本地 Git 仓库，或继续查看已保存的快照。' : '浏览已授权的模块与源码。当前账号为只读。' }}</p>
      </div>
      <button v-if="!repo" class="action" :disabled="!!busy" @click="loadHome()"><RefreshCw :class="{spin: busy}" />刷新</button>
    </div>
    <div v-if="error" class="notice danger" role="alert"><TriangleAlert />{{ error }}</div>
    <div v-if="busy" class="notice" role="status"><RefreshCw class="spin" />{{ busy }}</div>
    <template v-if="home && !repo">
      <div class="workspace-columns" :class="{single: !canWrite}">
        <section v-if="canWrite" class="paper">
          <h2><FolderGit2 />登记仓库</h2>
          <form class="entry-form" @submit.prevent="register()">
            <fieldset :disabled="!!busy || !session.roots.length">
              <label class="field">授权根目录
                <select v-model="form.root_key" required>
                  <option v-for="root in session.roots" :key="root" :value="root">{{ root }}</option>
                </select>
              </label>
              <label class="field">仓库相对路径
                <input v-model.trim="form.relative_path" placeholder="例如 titiler 或 examples/shop" required />
                <small>默认授权根在平台仓库同级的 <code>target-repos</code> 目录。</small>
              </label>
              <label class="field">分支、标签或提交号
                <input v-model.trim="form.ref" maxlength="255" placeholder="HEAD" required />
              </label>
              <button class="action primary" type="submit"><GitCommitHorizontal />登记并选择模块<ArrowRight /></button>
            </fieldset>
          </form>
          <div v-if="!session.roots.length" class="notice danger">当前账户没有可用的授权根。</div>
          <div v-if="home.sample" class="sample">
            <div class="sample-title"><Layers3 />TiTiler <code>{{ home.sample.ref.slice(0, 8) }}</code></div>
            <p>使用本机的地图切片服务样本，查看图像渲染模块。</p>
            <button class="text-link" :disabled="!!busy" @click="register(true)">登记 TiTiler 示例 <ArrowRight /></button>
          </div>
          <div v-else class="note"><ShieldCheck />仅读取本机已提交的代码，不改动原仓库。</div>
        </section>

        <div class="history-column">
          <section class="paper">
            <h2><Clock3 />最近的模块 <small>{{ home.scopes.length }}</small></h2>
            <div v-if="!home.scopes.length" class="nothing">
              <FolderTree /><strong>暂无已保存的模块</strong>
              <p>{{ canWrite ? '选择并冻结模块后，可在这里重新打开。' : '请等待维护者登记授权范围。' }}</p>
            </div>
            <button v-for="item in home.scopes" :key="item.index_id" class="record" :disabled="!!busy"
              @click="openScope(item.index_id)">
              <FileCode2 /><span><strong>{{ item.module }}</strong>
                <small>{{ home.repositories.find(row => row.repo_id === item.repo_id)?.relative_path }}
                · {{ home.repositories.find(row => row.repo_id === item.repo_id)?.revision.slice(0, 8) }}
                · {{ home.profiles[item.profile] || item.profile }}</small></span>
              <ChevronRight />
            </button>
          </section>
          <section class="paper">
            <h2><History />仓库快照 <small>{{ home.repositories.length }}</small></h2>
            <div v-if="!home.repositories.length" class="nothing compact">
              <GitCommitHorizontal /><p>暂无已登记的提交</p>
            </div>
            <button v-for="item in home.repositories" :key="item.repo_id" class="record" :disabled="!!busy"
              @click="reopen(item.repo_id)">
              <BookMarked /><span><strong>{{ item.root_key }} / {{ item.relative_path }}</strong>
                <small><code>{{ item.revision.slice(0, 12) }}</code> · {{ item.dirty ? '登记时有未提交改动' : '已固定版本' }}</small>
              </span><ChevronRight />
            </button>
          </section>
        </div>
      </div>
    </template>

    <template v-else-if="repo && home">
      <div v-if="repo.dirty" class="notice caution"><Info />登记时存在未提交改动或未跟踪文件，预览只包含已提交的版本。</div>
      <section class="paper snapshot-summary">
        <div class="summary-head"><FolderGit2 /><strong>{{ repo.root_key }} / {{ repo.relative_path }}</strong>
          <span><GitBranch />{{ repo.branch || '分离 HEAD' }}</span>
          <span>{{ repo.file_count }} 个文件条目</span><span>{{ repo.test_count }} 个测试文件</span>
        </div>
        <div class="commit-ref"><GitCommitHorizontal /><code>{{ repo.revision }}</code>
          <button class="icon-btn" aria-label="复制完整提交号" @click="copyRevision">
            <Check v-if="copied" /><Copy v-else />
          </button>
        </div>
        <details v-if="repo.test_dirs.length"><summary>测试目录（{{ repo.test_dirs.length }}）</summary>
          <code v-for="item in repo.test_dirs" :key="item">{{ item }}</code>
        </details>
      </section>
      <div class="workspace-columns choose-grid">
        <section class="paper choose-list">
          <h2><FolderTree />源码目录 <small>{{ filtered.length }}</small></h2>
          <div class="input-box"><Search /><input v-model="term" aria-label="筛选模块" placeholder="按目录路径筛选" /></div>
          <div ref="options" class="options">
            <button v-for="item in filtered" :key="item.path" :disabled="!canWrite || !!busy"
              :aria-pressed="item.path === modulePath" @click="modulePath = item.path">
              <FolderGit2 /><code>{{ item.path }}</code><small>{{ item.count }} 个 .py</small>
              <Check v-if="item.path === modulePath" />
            </button>
            <p v-if="!filtered.length">{{ term ? '没有匹配的目录' : '该提交中未找到包含生产源码的目录' }}</p>
          </div>
        </section>
        <section class="paper selection">
          <h2><LockKeyhole />范围确认</h2>
          <p class="field-label">选定模块</p>
          <code class="chosen">{{ modulePath || '请先选择一个源码目录' }}</code>
          <p v-if="selected" class="note">含 {{ selected.count }} 个候选源文件，实际许可清单以冻结结果为准。</p>
          <label class="field">测试配置
            <select v-model="profile" :disabled="!canWrite || !!busy">
              <option v-for="(label, key) in home.profiles" :key="key" :value="key">{{ label }} · {{ key }}</option>
            </select>
          </label>
          <div class="notice"><Info />本次只保存范围并解析代码结构。测试、配置文件只读，正式索引仍待接入。</div>
          <button v-if="canWrite" class="action primary" :disabled="!selected || !!busy" @click="freeze">
            冻结范围并预览 <ArrowRight />
          </button>
          <div v-else class="note">当前账户只可查看已登记的快照和模块。</div>
        </section>
      </div>
    </template>
  </main>
</template>
