<script setup lang="ts">
import { computed, ref } from 'vue'
import type { components } from '../api/schema'

const props = defineProps<{run:components['schemas']['RunDetail']; diff?:string|null; generated:boolean}>()
const expanded = ref(false)
const original = computed(()=>props.run.nodes.filter(n=>n.before==='passed').length)
const broken = computed(()=>props.run.nodes.filter(n=>n.before==='passed' && ['failed','error'].includes(n.after)))
const failures = computed(()=>[...props.run.nodes,...(props.run.added_nodes||[])].filter(n=>
  n.after!=='passed' && !(n.before==='skipped' && n.after==='skipped')))
const label:Record<string,string> = {
  passed:'通过',failed:'失败',error:'执行出错',skipped:'跳过',missing:'未收集',
  finished:'运行结束',queued:'排队中',running:'正在运行',timed_out:'超时',interrupted:'已中断',
}
const causes:Record<string,string> = {
  RUN_FAILED:'测试环境或执行过程出错', RUN_TIMED_OUT:'运行超时，部分用例没有结果',
  RUN_INTERRUPTED:'运行中断，结果不完整', BASELINE_INCOMPLETE:'修复前的测试记录不完整',
  COLLECTION_ERROR:'测试加载失败，请核对依赖和导入路径', NO_TESTS:'没有收集到测试',
  PATCH_APPLY_FAILED:'无法在当前版本应用补丁', RUN_CANCELLED:'这次运行已取消',
}
const reasons = computed(()=>new Set((props.run.blockers||[]).filter(b=>!b.includes(':')).map(b=>causes[b]||'执行环境异常，请展开技术明细核查')))
const title = computed(()=>{
  if (['queued','running'].includes(props.run.status)) return label[props.run.status]
  if (props.run.status!=='finished') return '测试未完整执行'
  if (broken.value.length) return '有 '+broken.value.length+' 项原本通过的检查现在失败了'
  if (props.run.blockers?.some(b=>b.startsWith('STILL_FAILING:'))) return '原有失败项仍未通过'
  if (props.run.blockers?.length) return '仍有阻断项，请核对测试结果'
  if (!props.run.total) return '没有可比较的测试'
  if (props.run.passed!==props.run.total) return '部分检查没有通过'
  return props.generated?'平台生成的测试全部通过，请核对未覆盖的行为':'本次项目测试全部通过'
})
// 只对照补丁中真实变更的说明行，不根据测试参数猜测业务断言。
const rule = computed(()=>{
  const lines=props.diff?.split('\n')||[]
  function extract(prefix:string) {
    return lines.find(line=>line.startsWith(prefix) && /^\s*(?:"""|'''|#)/.test(line.slice(1)))
      ?.slice(1).trim().replace(/^["'#\s]+|["'\s]+$/g,'').slice(0,160)
  }
  const before=extract('-'),after=extract('+')
  return before && after && before!==after ? {before,after}:null
})
function shortName(id:string) {
  const [path,...test]=id.split('::')
  return test.length?test.join(' · ').replace(/^test_/,'').replace(/\[(.*)\]$/,'  ·  参数 $1'):path
}
</script>

<template>
  <div class="outcome" :class="{bad:run.blockers?.length}" aria-live="polite">
    <h3>{{ title }}</h3>
    <p v-if="run.status==='finished'">修改前通过 <b>{{ original }}/{{ run.total }}</b>　修改后通过 <b>{{ run.passed }}/{{ run.total }}</b></p>
    <p v-if="run.diagnosis">{{ run.diagnosis }}</p>
    <template v-else><p v-for="message in reasons" :key="message">{{ message }}</p></template>
    <template v-if="run.status==='finished' && broken.length">
      <div v-if="rule" class="rules"><div>原说明<b>{{ rule.before }}</b></div><div>补丁中的说明<b>{{ rule.after }}</b></div></div>
      <p>该补丁未写入本地。请核对新要求是否改变了原有规则。若要修复缺陷，请保留原来合法的输入，并补充可复现的错误。</p>
    </template>
    <p v-else-if="run.status==='finished' && failures.length">请对照失败用例与预期行为，检查这轮修改是否覆盖了触发条件。</p>
  </div>
  <div v-if="run.status==='finished'">
    <div v-for="n in failures.slice(0,6)" :key="n.node_id" class="failure" :title="n.node_id">
      <span>{{ shortName(n.node_id) }}</span><strong>{{ label[n.before] }} → {{ label[n.after] }}</strong>
    </div>
    <p v-if="failures.length>6">其余 {{ failures.length-6 }} 项见逐项结果。</p>
  </div>
  <details v-if="run.blockers?.length"><summary>技术明细</summary><code v-for="b in run.blockers" :key="b">{{ b }}</code></details>
  <h3>测试对照 · {{ run.passed }}/{{ run.total }} · {{ label[run.status] }}</h3>
  <details :open="run.total<=5" @toggle="expanded=($event.target as HTMLDetailsElement).open">
    <summary>逐项结果</summary>
    <template v-if="expanded || run.total<=5">
      <article v-for="n in [...run.nodes,...(run.added_nodes||[])]" :key="n.node_id"><code>{{ n.node_id }}</code>
        {{ label[n.before] }} → {{ label[n.after] }} · {{ n.reason }} {{ n.duration_ms==null?'':n.duration_ms+' ms' }}
      </article>
    </template>
  </details>
</template>

<style scoped>
.outcome{background:#edf6ff;padding:18px 20px;border-radius:14px;margin:14px 0;line-height:1.6}
.bad{background:#fff5ed;color:#753807}
h3,p{margin:6px 0}
.rules{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:12px 0}
.rules div{background:#ffffffc9;border-radius:10px;padding:12px;color:#555}
.rules b,code{display:block;color:#202c3a;margin:5px 0;overflow-wrap:anywhere}
.failure,article{padding:12px 4px;border-bottom:1px solid #e3e8ef}
.failure{display:flex;justify-content:space-between;gap:12px}
.failure strong{color:#a53813;white-space:nowrap}
details{margin:16px 0}summary{cursor:pointer;color:#06c}
</style>
