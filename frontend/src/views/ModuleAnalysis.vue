<script setup lang="ts">
import { inject, type Ref } from 'vue'
import { reactive, ref, shallowRef } from 'vue'
import { Search, X, ArrowUpRight } from '@lucide/vue'
import { discoverRepo, type Hit, api, messageOf, RequestError, type AnalysisQuery, type AnalysisResult } from '../api/workspace'
import UiButton from '../components/UiButton.vue'

const props = defineProps<{ repoId:string; indexId: string; modulePath: string }>()
const emit = defineEmits<{ switchScope:[hit:Hit,issue:string,expected:string]; visit: [id: string, line: number]; repair: [issue: string, expected: string, stack: string] }>()
const page = inject<Ref<string>>('workspacePage')!
const modal = ref<HTMLElement>()
const pending = ref(false)
const error = ref('')
const data = shallowRef<AnalysisResult>()
// 表单和查询结果保留在当前模块中，跳转至源码再打开时可以继续对照。
const form = reactive<AnalysisQuery>({ mode: 'symbols', query: '', expected: '', stack: '', offset: 0 })
const symbolQuery = ref('')
const issue = ref('')
const outside = ref<Hit>()

/** 翻页复用已提交条件，编辑新条件时回到第一页。 */
async function run(offset = 0) {
  if (pending.value) return
  pending.value = true
  error.value = ''
  data.value = undefined
  form.offset = offset
  form.query = form.mode === 'symbols' ? symbolQuery.value : issue.value
  try {
    const request = { ...form }
    if (form.mode === 'symbols') request.expected = request.stack = ''
    outside.value=undefined
    if (request.mode==='locate') {
      const {matches} = await discoverRepo(props.repoId,request.query)
      if (matches[0]?.exact && !matches.some(m=>m.exact && m.path.startsWith(props.modulePath+'/'))) {
        outside.value=matches[0]
        return
      }
    }
    data.value = await api.analyze(props.indexId, request)
  } catch (reason) {
    error.value = reason instanceof RequestError && reason.code === 'HTTP_ERROR'
      ? '分析请求失败，请核对后端是否已启动并支持定位预览（0.3.0）。'
      : messageOf(reason)
  } finally {
    pending.value = false
    if (modal.value) modal.value.scrollTop = 0
  }
}

/** 初次打开列出跨文件定义；定位查询仅在用户主动提交时执行。 */
function show() {
  page.value = 'analysis'
  if (!data.value && form.mode === 'symbols') run()
}

function change(mode: AnalysisQuery['mode']) {
  if (mode === form.mode) return
  form.mode = mode
  data.value = undefined
  error.value = ''
  if (mode === 'symbols') run()
}

/** 定义和调用点均使用服务端给出的快照标识及行号。 */
function visit(item: {file_id: string; line: number}) {
  page.value = 'source'
  emit('visit', item.file_id, item.line)
}

function showExample(description: string) {
  change('locate')
  issue.value = description
  if (description.includes('透明度 alpha 为 50')) {
    form.expected = '半透明切片自动返回 PNG，完全不透明时仍返回 JPEG'
  }
  show()
  run()
}

function startRepair() {
  page.value = 'source'
  emit('repair', issue.value, form.expected || '', form.stack || '')
}

function locate() {
  change('locate')
  show()
}

function inspect(description:string, expected:string, stack:string) {
  Object.assign(form, {expected, stack})
  issue.value = description
  locate()
  run()
}
defineExpose({ show, showExample, locate, inspect })
</script>

<template>
  <div v-show="page==='analysis'" ref="modal" role="region"  class="analysis" aria-label="模块分析">
    <header>
      <h2>模块分析</h2>
      <code class="truncate">{{ modulePath }}</code>
      <UiButton size="icon" variant="ghost" aria-label="关闭模块分析" @click="page='source'"><X /></UiButton>
    </header>
    <nav aria-label="分析方式">
      <button :aria-pressed="form.mode === 'symbols'" :disabled="pending" @click="change('symbols')">符号与调用链</button>
      <button :aria-pressed="form.mode === 'locate'" :disabled="pending" @click="change('locate')">定位问题</button>
    </nav>
    <form @submit.prevent="run()">
      <fieldset :disabled="pending" @input="data = undefined">
        <input v-if="form.mode === 'symbols'" v-model="symbolQuery" placeholder="输入函数、类或文件路径" aria-label="检索模块符号" maxlength="4000" />
        <template v-else>
          <label for="issue">问题描述</label>
          <textarea id="issue" v-model="issue" rows="2" aria-label="实际行为" placeholder="描述实际行为与复现步骤" required maxlength="4000" />
          <details class="extra">
          <summary>补充预期行为或报错栈</summary>
          <input v-model="form.expected" placeholder="预期行为（选填）" aria-label="预期行为" maxlength="1500" />
          <textarea v-model="form.stack" rows="2" placeholder="报错栈（选填），支持相对路径:行号" aria-label="报错栈" maxlength="16000" />
          </details>
        </template>
        <UiButton type="submit" variant="primary" :busy="pending" :disabled="form.mode === 'locate' && !issue.trim()">
          <Search v-if="!pending" />{{ form.mode === 'symbols' ? '检索' : '定位候选' }}
        </UiButton>
      </fieldset>
    </form>
    <p v-if="pending" role="status">正在查找相关函数，首次分析可能需要一些时间…</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-if="outside && form.mode==='locate'">
      <h3>在其他目录中找到 {{ outside.name }}</h3>
      <p>{{ outside.path }} · 第 {{ outside.line }} 行</p>
      <UiButton variant="primary" @click="emit('switchScope',outside,issue,form.expected||'')">切换模块并继续定位</UiButton>
    </div>
    <template v-if="data">
      <div v-if="data.route !== 'symbols' && data.total" class="results-title">
        <h2>相关函数 · {{ data.results.length }}</h2>
        <UiButton size="small" @click="startRepair">进入修复任务</UiButton>
      </div>
      <details :open="data.route === 'symbols'">
      <summary>检索方式与分析统计</summary>
      <p class="counts">{{ data.definitions }} 个定义 · {{ data.calls }} 处静态调用 · {{ data.uncertain }} 处待复核</p>
      <details v-if="data.failed.length"><summary>{{ data.failed.length }} 个文件未纳入分析</summary>
        <p v-for="item in data.failed" :key="item">{{ item }}</p>
      </details>
      <p v-if="data.route === 'bm25'" class="warn">语义检索不可用，仅使用 BM25 和明确栈帧。</p>
      <p v-else-if="data.route === 'hybrid'">BM25 与本地 E5 各取前 20 名，按倒数排名融合，最多展示 3 个候选。</p>
      </details>
      <p v-if="data.route === 'bm25'" class="warn">语义检索不可用，可补充代码关键词或报错栈。</p>
      <p v-if="!data.total">没有匹配的定义。请尝试其他关键词或检查模块范围。</p>
      <article v-for="(item, i) in data.results" :key="item.symbol_id">
        <button class="target" @click="visit(item)">
          <strong>{{ form.offset + i + 1 }}. {{ item.name }}</strong><span v-if="item.score != null">查看源码</span><ArrowUpRight />
        </button>
        <code>{{ item.path }} · 第 {{ item.start }}–{{ item.end }} 行</code>
        <p v-if="item.frame">报错栈指向此处</p>
        <p v-else-if="item.semantic != null && !item.matched.length">语义检索返回了此候选，请核对片段。</p>
        <template v-if="item.score != null">
          <button class="evidence" @click="visit({ file_id: item.file_id, line: item.evidence_line })">
            查看第 {{ item.evidence_line }} 行起的片段
            <span v-if="item.matched.length"> · 命中 {{ item.matched.join('、') }}</span>
          </button>
          <details>
            <summary>查看代码与检索依据</summary>
            <pre>{{ item.snippet }}</pre>
            <p class="scores">关键词 {{ item.lexical ?? '未入榜' }} · 语义 {{ item.semantic ?? '未入榜' }} · 融合 {{ item.score.toFixed(6) }}</p>
          </details>
        </template>
        <details v-if="item.callers.length || item.callees.length">
          <summary>调用者 {{ item.callers.length }} · 调用目标 {{ item.callees.length }}</summary>
          <template v-for="side in (['callers', 'callees'] as const)" :key="side">
            <button v-for="(edge, n) in item[side]" :key="n" class="edge" @click="visit(edge)">
              <span :class="{warn: edge.uncertain}">{{ side === 'callers' ? '来自' : '调用' }} · {{ edge.uncertain ? '待复核' : '静态' }}</span>
              <strong>{{ edge.name }}</strong><code>{{ edge.path }}:{{ edge.line }}</code>
            </button>
          </template>
        </details>
        <small v-else>范围内未找到调用关系</small>
      </article>
      <footer v-if="data.route === 'symbols' && data.total > 30">
        <UiButton :disabled="!form.offset" @click="run(form.offset - 30)">上一页</UiButton>
        {{ form.offset + 1 }}–{{ form.offset + data.results.length }} / {{ data.total }}
        <UiButton :disabled="form.offset + 30 >= data.total" @click="run(form.offset + 30)">下一页</UiButton>
      </footer>
    </template>
  </div>
</template>

<style scoped>
/* 模块分析与代码面板共用主题变量，窄屏保留文件路径和跳转入口。 */
.analysis { width: min(840px, 95vw); max-height: 88dvh; margin: auto; padding: 0 23px 20px;
  background: var(--surface); color: var(--text); border: 1px solid var(--control-line); border-radius: 14px;
  overflow-wrap: anywhere; font-size: 14px; line-height: 1.55; }
.analysis::backdrop { background: rgb(30 45 70 / 22%); }
header, nav, footer { display: flex; gap: 15px; align-items: center; }
header { position: sticky; top: 0; background: var(--surface); padding: 16px 0; z-index: 1; }
h2 { font-size: 18px; flex-shrink: 0; margin: 0; }
header code { flex: 1; min-width: 0; }
nav { border-bottom: 1px solid var(--line); }
nav button { padding: 7px 0 10px; color: var(--muted); border-bottom: 2px solid transparent; }
nav button[aria-pressed=true] { color: var(--accent); border-color: currentColor; }
fieldset { border: 0; min-width: 0; padding: 0; margin: 16px 0; display: flex; gap: 10px; flex-wrap: wrap; }
input, textarea { border: 1px solid var(--control-line); background: var(--input); border-radius: 6px;
  padding: 9px 12px; font: inherit; color: inherit; min-width: 0; flex: 1; }
textarea, textarea + input { flex: 1 0 100%; resize: vertical; }
fieldset .action { align-self: flex-start; min-height: 40px; }
article { padding: 14px 0; border-top: 1px solid var(--line); }
p { margin: 10px 0; color: var(--secondary); }
code, small { display: block; color: var(--muted); font-size: 12px; margin: 4px 0; }
.target, .edge { display: flex; background: transparent; color: var(--accent); align-items: center;
  text-align: left; gap: 8px; max-width: 100%; padding: 3px 0; font-size: 14px; }
.target span { flex: none; font-size: 13px; }
strong { overflow-wrap: anywhere; }
.edge { flex-wrap: wrap; width: 100%; border-top: 1px solid var(--line); color: var(--secondary); padding: 8px; }
.edge code { width: 100%; }
.edge:hover { background: var(--hover); }
.target:hover strong { text-decoration: underline; }
summary { cursor: pointer; padding: 6px 0; color: var(--secondary); }
.warn { color: var(--warning); }
.scores { color: var(--accent); font-size: 13px; }
[role=alert] { color: var(--danger); }
.evidence { color: var(--secondary); font-size: 13px; text-align: left; }
.evidence:hover { color: var(--accent); }
pre { margin: 6px 0; padding: 10px; background: var(--input); white-space: pre-wrap;
  max-height: 152px; overflow: auto; border-radius: 6px; font: 13px/1.5 var(--mono); }
footer { justify-content: center; padding-top: 12px; }
@media(max-width: 600px) { .analysis { padding-inline: 13px; } }
.extra { flex: 1 1 60%; min-width: 0; }
.extra :is(input, textarea) { display: block; width: 100%; margin-top: 8px; }
.results-title { display: flex; justify-content: space-between; align-items: center; margin-top: 24px; }
fieldset label { width: 100%; font-weight: 600; }
.target { font-size: 16px; width: 100%; justify-content: flex-start; }
.target span { margin-left: auto; }
article { padding: 18px 0; }

.analysis {width:100%;height:calc(100dvh - 64px);max-height:none;box-sizing:border-box;margin:0 auto;border:none;border-radius:0;box-shadow:none;padding:0 max(32px,calc((100vw - 1280px)/2));background:white;color:var(--text)}
.analysis {overflow:auto} header {z-index:3}
</style>
