<script setup lang="ts">
import { computed, ref, onBeforeUnmount, watch } from 'vue'
import { ArrowRight, ChevronDown, ChevronUp, ChevronRight, Folder, GitCommitHorizontal, History, Search, CodeXml, FolderGit2, X } from '@lucide/vue'
import type { Registration, Workspace } from '../api/workspace'
import UiButton from '../components/UiButton.vue'
import UiNotice from '../components/UiNotice.vue'

// 手动登记与预设样例共用父级的提交逻辑。只读用户只能进入已授权的历史记录。
const props = defineProps<{
  home: Workspace
  editVersion: boolean
  roots: string[]
  form: Registration
  canWrite: boolean
  busy: boolean
}>()
defineEmits<{ register: [sample?: string]; openScope: [id: string]; reopen: [id: string] }>()

// 用快照编号关联模块，防止同名仓库和不同提交被混淆。
const history = computed(() => {
  const repositories = new Map(props.home.repositories.map(repo => [repo.repo_id, repo]))
  return props.home.scopes.map(scope => ({ scope, repo: repositories.get(scope.repo_id) }))
})
const manual = ref(true)
const query = ref('')
const projects = computed(() => Object.entries(props.home.local_repos ?? {}).flatMap(([root,names]) =>
  names.map(name => ({
    root, name,
    plain: props.home.plain_folders?.[root]?.includes(name),
    sample: props.home.sample?.relative_path === name && props.home.sample.root_key === root,
  }))
))
const filtered = computed(() => {
  const term = query.value.trim().toLocaleLowerCase()
  return projects.value.filter(p => (p.root + '/' + p.name).toLocaleLowerCase().includes(term))
})
const results = ref<HTMLElement>()
const above = ref(false)
const below = ref(false)
function measure() {
  const el = results.value
  above.value = !!el && el.scrollTop > 1
  below.value = !!el && el.scrollHeight - el.scrollTop > el.clientHeight + 1
}
const resize = new ResizeObserver(measure)
watch(results, el => {
  resize.disconnect()
  if (el) resize.observe(el)
  measure()
}, { flush:'post' })
watch(filtered, () => {
  if (results.value) results.value.scrollTop = 0
  measure()
}, { flush:'post' })
onBeforeUnmount(() => resize.disconnect())
function pageBy(direction:number) {
  const el = results.value
  if (el) el.scrollBy({ top:direction * (el.clientHeight + 2), behavior:'smooth' })
}
const recent = ref<HTMLDialogElement>()
const example = '颜色映射的透明度 alpha 为 50 时，自动导出的 JPEG 切片丢失了半透明效果。'
const issue = ref(example)
</script>

<template>
  <Teleport to="#tools">
    <UiButton variant="ghost" :disabled="busy" @click="recent?.showModal()"><History />历史记录</UiButton>
  </Teleport>
  <section class="landing">
    <div aria-hidden="true" class="art"><div><CodeXml /></div><Search /></div>
    <h1>选择代码仓库</h1>
    <p class="lead">选择项目，描述问题，定位并修复代码。</p>
    <div v-if="home.sample && canWrite" class="modes" role="group" aria-label="选择项目">
      <button :aria-pressed="manual" :disabled="busy" @click="manual = true">我的仓库</button>
      <button :aria-pressed="!manual" :disabled="busy" @click="manual = false">试用示例</button>
    </div>
    <form v-if="home.sample && !manual && canWrite" class="composer surface" @submit.prevent="$emit('register', issue.trim())">
      <label for="sample-issue"><FolderGit2 />TiTiler 图像切片示例</label>
      <textarea id="sample-issue" v-model="issue" aria-label="示例问题" rows="3" maxlength="4000"
        :disabled="busy" placeholder="描述遇到的问题" required />
      <div class="compose-actions">
        <button v-if="issue !== example" type="button" :disabled="busy" @click="issue = example">恢复示例</button>
        <span v-else>可直接定位，也可编辑问题</span>
        <UiButton type="submit" variant="primary" :busy="busy" :disabled="!issue.trim()">开始定位<ArrowRight /></UiButton>
      </div>
    </form>
    <section v-else-if="canWrite" class="registration surface">
      <p v-if="!home.sample" class="repo-help">未找到示例。可选择本机项目，或将 TiTiler 放入 target-repos 后刷新。</p>
      <div class="project-search">
        <Search aria-hidden="true" />
        <input type="search" v-model="query" placeholder="搜索项目名称" aria-label="搜索项目名称" autocomplete="off" />
        <span role="status">{{ query.trim() ? filtered.length + ' / ' : '' }}{{ projects.length }} 个项目</span>
        <template v-if="above || below">
          <button aria-label="上一组项目" :disabled="!above" @click="pageBy(-1)"><ChevronUp/></button>
          <button aria-label="下一组项目" :disabled="!below" @click="pageBy(1)"><ChevronDown/></button>
        </template>
      </div>
      <div v-if="filtered.length" ref="results" @scroll="measure" class="project-list" aria-label="本机项目" role="group">
        <button v-for="p in filtered" :key="p.root+'/'+p.name" class="record local-choice" :disabled="busy"
          :title="p.root+'/'+p.name"
          @click="Object.assign(form, { root_key:p.root, relative_path:p.name, ref:'HEAD' }); $emit('register')">
          <span class="project-icon" :class="{plain:p.plain}"><Folder v-if="p.plain"/><FolderGit2 v-else/></span>
          <span class="record-body"><strong>{{ p.name }}</strong>
            <small v-if="p.plain || p.sample || roots.length > 1">{{ roots.length > 1 ? p.root + ' ' : '' }}{{ p.plain ? '普通文件夹 · 自动建仓' : p.sample ? '图像切片示例' : '' }}</small>
          </span><ChevronRight />
        </button>
      </div>
      <div v-else class="project-empty">
        <template v-if="query.trim()">没有匹配的项目。<button @click="query=''">清空搜索</button></template>
        <template v-else>将 Python 项目放入 target-repos 后刷新，或在下方填写相对路径。</template>
      </div>
      <p class="repo-help">普通文件夹首次接入时自动创建本地 Git 提交，不上传。已有仓库只读已提交版本。</p>
      <details class="manual-entry" :open="editVersion || !projects.length">
        <summary>手动输入路径或指定版本</summary>
      <form class="entry-form" @submit.prevent="$emit('register')">
        <fieldset :disabled="busy || !roots.length">
          <label class="field">其他项目的相对路径
            <input v-model.trim="form.relative_path" placeholder="例如 titiler 或 examples/shop" spellcheck="false" required />
            <small>将项目放到平台同级的 target-repos 文件夹，刷新后即可选择</small>
          </label>
          <details :open="editVersion">
            <summary>目录与版本 · {{ form.root_key }} / {{ form.ref }}</summary>
            <label class="field">授权根目录
              <select v-model="form.root_key" required>
                <option v-for="root in roots" :key="root" :value="root">{{ root }}</option>
              </select>
            </label>
            <label class="field">分支、标签或提交号
              <input v-model.trim="form.ref" maxlength="255" placeholder="HEAD" spellcheck="false" @blur="form.ref ||= 'HEAD'" />
            </label>
          </details>
          <UiButton variant="primary" type="submit" :disabled="busy || !roots.length">选择模块<ArrowRight /></UiButton>
        </fieldset>
      </form>
      </details>
      <UiNotice v-if="!roots.length" tone="error">当前账户没有可用的授权根。</UiNotice>
    </section>
    <UiButton v-else @click="recent?.showModal()">查看已有模块</UiButton>
  </section>
  <dialog ref="recent" class="recent" aria-label="历史记录">
    <header><h2>历史记录</h2><UiButton variant="ghost" size="icon" aria-label="关闭历史" @click="recent?.close()"><X /></UiButton></header>
    <div class="history-column">
      <section>
        <h2>最近的模块 <span class="count">{{ history.length }}</span></h2>
        <div v-if="!history.length" class="empty">
          <strong>暂无已保存的模块</strong>
          <span>{{ canWrite ? '确认分析范围后，模块会出现在这里。' : '等待维护者登记授权范围。' }}</span>
        </div>
        <button v-for="{scope, repo} in history" :key="scope.index_id" class="record"
          :disabled="busy" @click="recent?.close(); $emit('openScope', scope.index_id)">
          <Folder /><span class="record-body">
            <code>{{ scope.module }}</code>
            <small>{{ repo?.relative_path }} · {{ repo?.revision.slice(0, 8) }} · {{ home.profiles[scope.profile] || scope.profile }}</small>
          </span><ChevronRight />
        </button>
      </section>
      <section v-if="home.repositories.length">
        <h2>仓库快照 <span class="count">{{ home.repositories.length }}</span></h2>
        <div v-if="!home.repositories.length" class="empty"><span>暂无已登记的提交</span></div>
        <button v-for="item in home.repositories" :key="item.repo_id" class="record"
          :disabled="busy" @click="recent?.close(); $emit('reopen', item.repo_id)">
          <GitCommitHorizontal /><span class="record-body">
            <code>{{ item.root_key }} / {{ item.relative_path }}</code>
            <small>{{ item.revision.slice(0, 12) }} · <span :class="{dirty: item.dirty}">{{ item.dirty ? '登记时有未提交改动' : '已固定版本' }}</span></small>
          </span><ChevronRight />
        </button>
      </section>
    </div>
  </dialog>
</template>
