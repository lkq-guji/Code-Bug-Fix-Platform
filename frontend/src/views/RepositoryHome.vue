<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, ChevronRight, Folder, GitCommitHorizontal, History, Search, CodeXml, FolderGit2, X } from '@lucide/vue'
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
    <p class="lead">先看懂一个模块，再扫描可疑代码或运行测试找问题。</p>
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
      <p v-if="!home.sample" class="repo-help">未找到示例，请检查 target-repos/titiler 和示例测试配置后刷新。</p>
      <p class="repo-help">选择本机仓库，读取最近一次提交的 Python 代码。</p>
      <template v-for="(names, root) in home.local_repos" :key="root">
        <button v-for="name in names" :key="name" class="record local-choice" :disabled="busy"
          @click="Object.assign(form, {root_key: root, relative_path: name, ref: 'HEAD'}); $emit('register')">
          <FolderGit2 /><span class="record-body"><strong>{{ name }}</strong>
          <small v-if="home.sample?.relative_path === name && home.sample.root_key === root">TiTiler 图像切片 · {{ name === 'titiler-alpha' ? '含已知缺陷和回归测试，推荐体验' : '可体验源码分析' }}</small>
          <small v-else-if="roots.length > 1">{{ root }}</small></span><ChevronRight />
        </button>
      </template>
      <form class="entry-form" @submit.prevent="$emit('register')">
        <fieldset :disabled="busy || !roots.length">
          <label class="field">其他仓库的相对路径
            <input v-model.trim="form.relative_path" placeholder="例如 titiler 或 examples/shop" spellcheck="false" required />
            <small>默认从平台同级的 target-repos 文件夹读取</small>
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
