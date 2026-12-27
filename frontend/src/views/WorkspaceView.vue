<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, reactive, ref, shallowRef } from 'vue'
import { ArrowLeft, RefreshCw } from '@lucide/vue'
import UiButton from '../components/UiButton.vue'
import UiNotice from '../components/UiNotice.vue'
import RepositoryHome from './RepositoryHome.vue'
import ModuleScope from './ModuleScope.vue'
import '../workspace.css'
import {
  api, messageOf, RequestError, type Preview, type Registration, type Repository, type Session, type Workspace,
} from '../api/workspace'

// 编辑器与文件树只在真正打开模块后加载，首页不下载 CodeMirror。
const ModulePreview = defineAsyncComponent(() => import('./ModulePreview.vue'))
const props = defineProps<{ session: Session }>()
const canWrite = computed(() => props.session.role === 'maintainer')
const home = shallowRef<Workspace>()
const repo = shallowRef<Repository>()
const guided = ref('')
const tree = shallowRef<Preview>()
const discover = ref(false)
const draft = ref<{issue:string; expected:string; stack:string}>()
function prepared(result: Preview, input: NonNullable<typeof draft.value>) {
  draft.value = input
  discover.value = false
  guided.value = ''
  tree.value = result
}
const busy = ref('')
const error = ref('')
const editVersion = ref(false)
const modulePath = ref('')
// 由工作区持有登记参数，返回首页时还原上一次手动输入。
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
          await restoreModule(position.index)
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
  const example = home.value?.sample
  const same = example && result.root_key === example.root_key && result.relative_path === example.relative_path
  const hint = preferred || (same ? example.module : '')
  modulePath.value = result.modules.find(item => item.path === hint)?.path || [...result.modules].sort((a,b) => b.count-a.count)[0]?.path || ''
  window.scrollTo(0, 0)
}

/** 示例使用固定提交并复用已授权范围，手动登记后由用户选择模块。 */
function register(sample = '') {
  const example = sample ? home.value?.sample : null
  const body: Registration = example
    ? { root_key: example.root_key, relative_path: example.relative_path, ref: example.ref }
    : { ...form }
  return run('正在接入项目，首次使用普通目录会自动创建本地版本', async () => {
    const result = await api.register(body, requestKey('register', body)).catch(reason => {
      if (example && reason instanceof RequestError && ['REF_UNKNOWN', 'SNAPSHOT_UNAVAILABLE'].includes(reason.code)) {
        throw new RequestError('TiTiler 示例版本不可读，请按 README 第 2 节获取固定提交 ' + example.ref + ' 后重试。', reason.code)
      }
      throw reason
    })
    lastRequest.input = ''
    editVersion.value = false
    if (example) {
      const previous = home.value?.scopes.find(scope => scope.repo_id === result.repo_id
        && scope.module === example.module && scope.profile === example.profile)
      const range = { module: example.module, profile: example.profile }
      const ticket = previous ?? await api.freeze(result.repo_id, range, requestKey(result.repo_id, range))
      try {
        tree.value = await api.preview(ticket.index_id)
      } catch (reason) {
        if (!previous || !(reason instanceof RequestError) || reason.code !== 'SCOPE_CHANGED') throw reason
        const updated = await api.freeze(result.repo_id, range, requestKey(result.repo_id, range))
        tree.value = await api.preview(updated.index_id)
      }
      guided.value = sample
      lastRequest.input = ''
      return
    }
    choose(result)
    home.value = await api.home()
  })
}

/** 只在服务端冻结成功后显示预览。失败重试会得到相同的范围标识。 */
function freeze(module: string, profile: string, issue='', stack='', expected='') {
  const current = repo.value
  if (!current || !current.modules.some(item => item.path === module)) return
  const body = { module, profile }
  return run('正在核对范围并解析文件', async () => {
    const ticket = await api.freeze(current.repo_id, body, requestKey(current.repo_id, body))
    tree.value = await api.preview(ticket.index_id)
    discover.value = !issue
    if (issue) draft.value = {issue,stack,expected}
    lastRequest.input = ''
    window.scrollTo(0, 0)
  })
}

/** 最近模块按索引编号重开，始终使用原先冻结的提交。 */
function openScope(id: string) {
  return run('正在读取已登记的模块', () => restoreModule(id))
}

async function restoreModule(id: string) {
  try {
    tree.value = await api.preview(id)
  } catch (reason) {
    const saved = home.value?.scopes.find(scope => scope.index_id === id)
    if (!saved || !(reason instanceof RequestError) || reason.code !== 'SCOPE_CHANGED') throw reason
    sessionStorage.removeItem('preview-position')
    choose(await api.describe(saved.repo_id), saved.module)
    error.value = '测试配置已更新，请重新确认分析范围。'
  }
  window.scrollTo(0, 0)
}

/** 快照入口重新展示可选目录，允许同一提交下设置其他模块。 */
function reopen(id: string) {
  return run('正在读取固定提交', async () => choose(await api.describe(id)))
}

function changeVersion() {
  if (!tree.value) return
  const { root_key, relative_path } = tree.value.snapshot
  Object.assign(form, { root_key, relative_path, ref: 'HEAD' })
  editVersion.value = true
  back()
}

function configure() {
  const saved = tree.value?.scope
  if (!saved) return
  sessionStorage.removeItem('preview-position')
  discover.value = false
  draft.value = undefined
  tree.value = repo.value = undefined
  guided.value = ''
  run('正在重新检测测试', async () => choose(await api.describe(saved.repo_id), saved.module))
}

/** 主动返回首页时清除定位记录，并刷新刚登记的快照和模块。 */
function back() {
  discover.value = false
  draft.value = undefined
  sessionStorage.removeItem('preview-position')
  repo.value = undefined
  tree.value = undefined
  guided.value = ''
  loadHome()
}

onMounted(() => {
  const navigation = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined
  if (navigation?.type !== 'reload') sessionStorage.removeItem('preview-position')
  loadHome(true)
})
</script>

<template>
  <ModulePreview v-if="tree" :key="tree.scope.index_id" :discover="discover" :draft="draft" @prepared="prepared" :tree="tree" :can-write="canWrite" :guided="guided" @back="back" @version="changeVersion" @configure="configure" />
  <main v-else class="workspace-shell">
    <Teleport to="#tools">
      <UiButton v-if="!repo" aria-label="刷新" title="刷新仓库" variant="ghost" :busy="!!busy" @click="loadHome()">
        <RefreshCw v-if="!busy" />
      </UiButton>
    </Teleport>
    <div v-if="repo" class="work-title">
      <UiButton v-if="repo" size="icon" variant="ghost" :disabled="!!busy" aria-label="返回仓库"
        title="返回仓库" @click="back"><ArrowLeft /></UiButton>
      <h1>定位问题</h1>
    </div>
    <UiNotice v-if="error" tone="error">{{ error }}</UiNotice>
    <UiNotice v-if="busy" tone="busy">{{ busy }}</UiNotice>
    <RepositoryHome v-if="home && !repo" :home="home" :edit-version="editVersion" :roots="session.roots" :form="form" :can-write="canWrite"
      :busy="!!busy" @register="register" @reopen="reopen" @open-scope="openScope" />
    <ModuleScope v-else-if="repo && home" :repo="repo" :profiles="home.profiles" :initial-module="modulePath"
      :can-write="canWrite" :busy="!!busy" @freeze="freeze" />
  </main>
</template>
