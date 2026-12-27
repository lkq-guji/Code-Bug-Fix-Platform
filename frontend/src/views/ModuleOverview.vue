<script setup lang="ts">
import { inject, type Ref } from 'vue'
import { computed, ref, shallowRef } from 'vue'
import UiButton from '../components/UiButton.vue'
import { send, messageOf, type Preview } from '../api/workspace'

type Location = {path:string; file_id:string}
type Link = Location & {name:string; line:number; outgoing:boolean; uncertain:boolean; site:number}
type FunctionInfo = {purpose?:string;files?:string[];inputs:string[]; outputs:string[]; steps:{label:string;line:number;count:number}[]; name:string; line:number; description:string; links:Link[]}
type FileInfo = Location & {description:string; functions:FunctionInfo[]}
type Finding = Location & {name:string; line:number; issue:string; expected:string}
type Overview = {files:FileInfo[]; findings:Finding[]; errors:string[]}
const props = defineProps<{scope:Preview['scope']; canWrite:boolean}>()
const emit = defineEmits<{visit:[id:string,line:number]; locate:[]; check:[]; inspect:[issue:string,expected:string,stack:string]}>()
const page = inject<Ref<string>>('workspacePage')!

const data = shallowRef<Overview>()
const scan = ref(false)
const selected = ref(0)
const current = computed(()=>data.value?.files[selected.value])
const error = ref('')
const loading = ref(false)
async function show() {
  page.value = 'guide'
  if (data.value || loading.value) return
  loading.value = true
  error.value = ''
  try { data.value = await send<Overview>('/indexes/'+props.scope.index_id+'/overview') }
  catch (e) { error.value = messageOf(e) }
  finally { loading.value = false }
}
function visit(location:Location, line:number) {
  page.value = 'source'
  emit('visit',location.file_id,line)
}
function inspect(hit:Finding) {
  page.value = 'source'
  emit('inspect',hit.name+' '+hit.issue,hit.expected,'File "'+hit.path+'", line '+hit.line)
}
function grouped(links:Link[]) {
  const groups = new Map<string,Link & {count:number}>()
  for (const link of links) {
    const key = [link.file_id, link.line, link.outgoing, link.uncertain].join(':')
    const item = groups.get(key)
    if (item) item.count++
    else groups.set(key,{...link,count:1})
  }
  return Array.from(groups.values())
}
defineExpose({show})
</script>

<template>
  <div v-show="page==='guide'"  role="region" class="guide"  aria-label="代码导览">
    <header>
      <div><small>{{ scope.module }}</small><h2>{{ scan ? '有哪些可疑的地方？' : '这个模块做什么？' }}</h2></div>
      <UiButton @click="page='source'">查看源码</UiButton>
    </header>
    <nav>
      <UiButton :variant="scan?'ghost':'primary'" @click="scan=false">文件与调用关系</UiButton>
      <UiButton :variant="scan?'primary':'ghost'" @click="scan=true">扫描可疑代码</UiButton>
      <UiButton @click="page='source'; emit('locate')">我有问题描述</UiButton>
    </nav>
    <p v-if="loading">正在读取文件说明、解析函数和调用关系…</p>
    <p v-if="error" role="alert">{{ error }} <UiButton @click="show">重试</UiButton></p>
    <template v-if="data">
      <p v-if="data.errors.length">{{ data.errors.length }} 个文件未能完整解析，调用关系可能不全。</p>
      <div v-if="scan" class="findings">
        <h3>{{ data.findings.length ? '发现 '+data.findings.length+' 条线索，需核对实际行为' : '没有命中这几类风险，仍可能存在业务错误' }}</h3>
        <p>已检查语法、可变默认参数、忽略异常、除以零和常量比较。下一步可运行检查，看哪些行为与预期不符。</p>
        <article v-for="(hit,i) in data.findings" :key="i">
          <strong>{{ hit.issue }}</strong><p>{{ hit.expected }}</p>
          <button @click="visit(hit,hit.line)">{{ hit.path }} · 第 {{ hit.line }} 行</button>
          <UiButton v-if="hit.name" size="small" @click="inspect(hit)">定位相关函数</UiButton>
        </article>
      </div>
      <div v-else-if="current" class="map">
        <aside>
          <small>按调用关系数量排序 · {{ data.files.length }} 个文件</small>
          <button v-for="(file,i) in data.files" :key="file.file_id" :aria-pressed="selected===i" @click="selected=i">
            {{ file.path.slice(scope.module.length+1) }}<small>{{ file.description || file.functions.length+' 个函数' }}</small>
          </button>
        </aside>
        <section :key="current.file_id">
          <button @click="visit(current,1)">{{ current.path }}</button>
          <h3>{{ current.description || (current.functions.length ? '主要函数和调用关系' : '本文件没有函数定义，可查看源码了解配置或声明。') }}</h3>
          <details v-for="(fn,i) in current.functions" :key="fn.line" :open="i===0">
            <summary>{{ fn.purpose || fn.description || fn.name }} <small v-if="fn.purpose || fn.description">{{ fn.name }}</small></summary>
            <button @click="visit(current,fn.line)">查看定义 · 第 {{ fn.line }} 行</button>
            <div class="io"><div><small>接收的数据</small><strong>{{ fn.inputs.join('、') || '无需传参' }}</strong></div>
              <div><small>返回结果</small><strong>{{ fn.files?.length ? '写入 '+fn.files.join('、') : fn.outputs.join(' / ') || '没有显式返回值' }}</strong></div></div>
            <ol v-if="fn.steps.length" class="flow">
              <li v-for="step in fn.steps" :key="step.label"><button @click="visit(current,step.line)">{{ step.label }}</button>
                <small>{{ step.count>1 ? step.count+' 处 · ':'' }}第 {{ step.line }} 行</small></li>
            </ol>
            <details v-if="fn.links.length"><summary>查看依赖与影响 · {{ fn.links.length }} 处</summary>
              <div v-for="(link,j) in grouped(fn.links)" :key="j" class="link">
                {{ link.outgoing ? '依赖' : '可能影响' }}
                <button :title="link.path" @click="visit(link,link.outgoing?link.line:link.site)">{{ link.name }}</button>
                <small>{{ link.path.split('/').pop() }} · {{ link.count }} 处 {{ link.uncertain ? '· 待核实' : '' }}</small>
              </div>
            </details>
          </details>
        </section>
      </div>
    </template>
    <footer v-if="canWrite">
      <span>{{ scope.auto_profile==='auto_checks' || scope.profile==='auto_checks' ? '平台会自动准备测试，检查语法和可识别的业务规则。' : '不知道哪里出错？先用测试找线索。' }}</span>
      <UiButton variant="primary" @click="page='source'; emit('check')">{{ scope.status==='ready'?'查看检查结果':scope.auto_profile?'准备自动检查':'用测试找问题' }}</UiButton>
    </footer>
  </div>
</template>

<style scoped>
.guide {width:min(1080px,92vw);padding:0;border:0;border-radius:22px;color:var(--text);box-shadow:0 18px 70px #13274025}

header,nav,footer {display:flex;align-items:center;gap:12px;padding:18px 28px;justify-content:space-between}
nav {justify-content:flex-start;padding-top:0}
header h2 {margin:6px 0 0;font-size:25px}
.map,.findings {height:clamp(270px,52vh,620px);border-block:1px solid var(--line)}
.map {display:grid;grid-template-columns:30% 1fr}
aside,section,.findings {padding:20px 26px;overflow:auto;overflow-wrap:anywhere}
aside {background:#f6f8fb;padding:18px}
aside button small {display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:100%}
aside button {display:grid;grid-template-columns:minmax(0,1fr);justify-items:start;width:100%;gap:4px;text-align:left;border-radius:12px;padding:12px;margin-top:6px}
aside button:hover,aside button[aria-pressed=true] {background:#e2edff;color:var(--accent)}
small,p,footer span,.link {font-size:14px;color:var(--secondary);line-height:1.6}
.guide>p {padding:12px 28px}
section button,article>button:first-of-type {color:var(--accent);margin:4px 12px 4px 0;text-align:left}
h3 {font-size:18px;margin:12px 0 16px;line-height:1.6}
details,article {padding:14px 0;border-top:1px solid var(--line)}
summary {cursor:pointer;line-height:1.6;font-weight:550}
summary small {margin-left:8px;font-weight:400}

.guide {width:100%;height:calc(100dvh - 64px);max-height:none;box-sizing:border-box;margin:0 auto;border:none;border-radius:0;box-shadow:none;padding:0 max(32px,calc((100vw - 1280px)/2));background:white;color:var(--text)}
.guide {display:flex;flex-direction:column}
.map,.findings {flex:1;min-height:0;height:auto;border-radius:18px;border:1px solid var(--line)}
.io {display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:12px 0}
.io div {background:#f3f7fc;padding:14px;border-radius:12px;display:grid;gap:5px;min-width:0}
.flow {counter-reset:flow;list-style:none;padding:0}
.flow li {display:flex;align-items:center;gap:10px;border-bottom:1px solid #edf1f6;padding:7px 0}
.flow li::before {counter-increment:flow;content:counter(flow);color:#0066cc;background:#eef6ff;padding:4px 9px;border-radius:18px}
.flow small {margin-left:auto;white-space:nowrap}
</style>
