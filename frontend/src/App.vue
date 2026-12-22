<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import {
  ArrowUpRight, BookOpen, Check, ChevronRight, CodeXml, Copy, Database,
  FileJson, RefreshCw, Search, Server, TriangleAlert, X,
} from '@lucide/vue'
import { describeType, getEndpoints, getHealth, type Endpoint, type HealthStatus } from './api/platform'

// 服务状态与规范独立更新，某个请求失败时仍能查看另一个请求的结果。
const health = ref<HealthStatus>() // 从后端实时获取的数据库状态
const endpoints = ref<Endpoint[]>([]) // 根据 OpenAPI 构建的列表
const healthError = ref('') // 健康检查失败时在状态栏提示
const specError = ref('') // 获取规范失败时在列表区提供重试入口
const refreshedAt = ref('') // 最近一次检查结束的本地时间
const loading = ref(false) // 两个请求都结束后才允许再次刷新
const query = ref('') // 搜索框原始输入
const owner = ref('') // 负责人筛选值，空串表示全部
const selectedId = ref('') // 筛选后首项兜底，清空筛选时恢复原选择
const copyState = ref('') // 剪贴板操作的临时反馈
// 分组键对应后端路由声明中的 x-owner。
const owners = [
  { key: '', label: '全部' },
  { key: 'core', label: '核心开发' },
  { key: 'runner', label: '验证评测' },
]
// 参数位置沿用 OpenAPI 键名，展示时转换为中文。
const locations: Record<string, string> = {
  path: '路径', query: '查询', header: '请求头', body: '请求体', cookie: 'Cookie',
}

// 检索同时匹配编号、中文标题、HTTP 方法和实际路由。
const filtered = computed(() => {
  const term = query.value.trim().toLowerCase() // 忽略首尾空格和英文大小写
  return endpoints.value.filter(item => {
    // 逐个拼接接口的可搜索字段，同时满足分组和关键词条件才展示。
    const text = [item.id, item.summary, item.method, item.path].join(' ')
    return (!owner.value || owner.value === item.owner) && text.toLowerCase().includes(term)
  })
})
// 当前选择不可见时显示首个结果，列表为空时由模板显示空状态。
const active = computed(() => filtered.value.find(item => item.id === selectedId.value) ?? filtered.value[0])
// 应用和数据库都通过检查才显示服务正常。
const online = computed(() => health.value?.status === 'ok' && health.value.database === 'ok')

// 统一处理连接中断与超时，保留后端返回的状态码。
function errorText(error: unknown) {
  // fetch 超时与网络错误的类型不同，分别提示等待重试和检查配置。
  if (error instanceof DOMException && error.name === 'TimeoutError') return '连接超时'
  if (error instanceof TypeError) return '请检查后端服务与代理地址'
  return error instanceof Error ? error.message : '请求失败'
}

/** 刷新时保留当前筛选条件，防止同时发起重复的健康检查。 */
async function refresh() {
  if (loading.value) return
  loading.value = true
  // 分别记录两个并行请求的结果，任一失败都不会中断另一项。
  const [status, spec] = await Promise.allSettled([getHealth(), getEndpoints()])
  if (status.status === 'fulfilled') {
    health.value = status.value
    healthError.value = ''
  } else {
    // 移除上次成功的状态，避免服务离线后仍显示正常。
    health.value = undefined
    healthError.value = errorText(status.reason)
  }
  if (spec.status === 'fulfilled') {
    endpoints.value = spec.value
    specError.value = ''
  } else {
    // 接口规范可能已更新，加载失败时不再展示旧路由。
    endpoints.value = []
    specError.value = errorText(spec.reason)
  }
  refreshedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  loading.value = false
}

// 切换到新接口时清除上一条路径的复制提示。
let copyTimer: number | undefined
watch(active, () => { copyState.value = '' })

// 复制路由模板本身，路径参数留给联调时替换。
async function copyPath(path: string) {
  // 连续复制时取消旧定时器，使最新的提示完整显示 1800 毫秒。
  window.clearTimeout(copyTimer)
  try {
    await navigator.clipboard.writeText(path)
    copyState.value = '已复制路径'
  } catch {
    // 浏览器拒绝写入剪贴板时仍可手动选中路径。
    copyState.value = '请手动选择路径复制'
  }
  copyTimer = window.setTimeout(() => { copyState.value = '' }, 1800)
}

// 页面初次挂载与手动刷新共用检查流程。
onMounted(refresh)
</script>

<template>
  <header>
    <div class="wrap nav">
      <span class="brand"><CodeXml :size="23" /></span>
      <strong>真实仓库智能缺陷定位与修复平台</strong>
      <!-- 通过同源代理在新标签页打开后端交互文档或原始规范。 -->
      <nav>
        <a href="/docs" target="_blank" rel="noopener">
          <BookOpen /> Swagger <ArrowUpRight class="external" />
        </a>
        <a href="/openapi.json" target="_blank" rel="noopener">
          <FileJson /> OpenAPI <ArrowUpRight class="external" />
        </a>
      </nav>
    </div>
  </header>
  <main class="wrap">
    <div class="title-bar">
      <h1>接口联调</h1>
      <span class="updated" aria-live="polite">{{ loading ? '正在检查服务' : refreshedAt + ' 更新' }}</span>
      <button class="refresh" :disabled="loading" @click="refresh">
        <RefreshCw :class="{ spin: loading }" /> 刷新
      </button>
    </div>
    <!-- 仅在健康检查成功时展示实际表数与版本，失败时显示原因。 -->
    <div class="status-bar" role="status">
      <span class="status" :class="{ good: online, warn: !online && !loading }">
        <i />{{ online ? '服务正常' : loading ? '检查中' : '服务异常' }}
      </span>
      <template v-if="health">
        <span><Server /> 平台版本 <code>v{{ health.version }}</code></span>
        <span><Database /> SQLite <code>{{ health.database }}</code></span>
        <span>数据表 <b>{{ health.table_count }}</b></span>
        <span>结构版本 <code>v{{ health.schema_version }}</code></span>
      </template>
      <span v-else-if="healthError">健康检查失败，{{ healthError }}</span>
    </div>

    <!-- 业务列表只显示服务端登记的契约，搜索和筛选不会发起写操作。 -->
    <div v-if="specError" class="empty panel" role="alert">
      <TriangleAlert /> 接口规范加载失败，{{ specError }}
      <button class="refresh" :disabled="loading" @click="refresh">重新连接</button>
    </div>
    <div v-else class="panel">
      <aside>
        <div class="toolbar">
          <div class="search">
            <Search />
            <input v-model="query" placeholder="搜索接口、路径或编号" aria-label="搜索接口、路径或编号" />
            <button v-if="query" aria-label="清空搜索" @click="query = ''"><X /></button>
          </div>
          <!-- 遍历负责人分组，点击后只更新本地筛选条件。 -->
          <div class="filters">
            <button v-for="group in owners" :key="group.key"
              :aria-pressed="owner === group.key" @click="owner = group.key">
              {{ group.label }}
            </button>
            <span>{{ filtered.length }} 项</span>
          </div>
        </div>
        <!-- 以接口编号标识每行，选中后更新右侧详情。 -->
        <div class="list" aria-label="接口列表">
          <button v-for="item in filtered" :key="item.id" :aria-pressed="item.id === active?.id"
            :title="item.path" @click="selectedId = item.id">
            <code class="method" :class="item.method">{{ item.method }}</code>
            <code class="endpoint-id">{{ item.id }}</code>
            <span>{{ item.summary }}</span><ChevronRight />
          </button>
        </div>
      </aside>

      <!-- 详情中的预留标记由服务端声明，复制操作只读取路径。 -->
      <section v-if="active" :key="active.id" class="detail" aria-label="接口详情">
        <div class="meta">
          <code>{{ active.id }}</code>
          <span>{{ owners.find(group => group.key === active?.owner && group.key)?.label }}</span>
          <span v-if="active.stage === 'reserved'" class="reserved">预留接口</span>
        </div>
        <h2>{{ active.summary }}</h2>
        <div class="route">
          <code class="method" :class="active.method">{{ active.method }}</code>
          <code>{{ active.path }}</code>
          <button title="复制路径" aria-label="复制路径" @click="copyPath(active.path)">
            <Check v-if="copyState === '已复制路径'" /><Copy v-else />
            <span v-if="copyState" role="status">{{ copyState }}</span>
          </button>
        </div>
        <p v-if="active.description">{{ active.description }}</p>
        <h3>请求参数</h3>
        <!-- 同名字段按位置区分，逐项解析类型，未知位置保留原文。 -->
        <table v-if="active.parameters.length">
          <thead><tr><th>字段</th><th>位置</th><th>类型</th><th>必填</th></tr></thead>
          <tbody>
            <tr v-for="field in active.parameters" :key="field.in + field.name">
              <td><code>{{ field.name }}</code><small v-if="field.description">{{ field.description }}</small></td>
              <td>{{ locations[field.in] || field.in }}</td>
              <td><code>{{ describeType(field.schema) }}</code></td>
              <td>{{ field.required ? '是' : '否' }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else>此接口无需参数</p>
        <h3>响应状态</h3>
        <!-- 按接口规范逐项列出响应码和说明，突出成功状态。 -->
        <div v-for="(response, code) in active.responses" :key="code" class="response">
          <code :class="{ success: Number(code) < 300 }">{{ code }}</code>{{ response.description }}
        </div>
      </section>
      <!-- 区分加载中、筛选无结果和没有业务接口三种状态。 -->
      <div v-else class="empty">
        {{ loading ? '正在读取接口规范' : endpoints.length ? '没有匹配的接口' : '暂无已登记的业务接口' }}
        <button v-if="!loading && endpoints.length" class="refresh" @click="query = ''; owner = ''">清除筛选</button>
      </div>
    </div>
  </main>
</template>
