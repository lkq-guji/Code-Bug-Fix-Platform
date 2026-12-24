<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { Braces, CodeXml, FolderGit2, LogOut, RefreshCw } from '@lucide/vue'
import { api, messageOf, RequestError, setToken, type Session } from './api/workspace'
import ApiConsole from './views/ApiConsole.vue'
import LoginPanel from './views/LoginPanel.vue'
import WorkspaceView from './views/WorkspaceView.vue'
import './workspace.css'

// 联调页面仍可在未登录时查看公开的健康检查与 OpenAPI。
const inConsole = ref(location.hash === '#api')
const user = ref<Session>()
const first = ref(false) // 首次使用时在本机创建维护者
const booting = ref(true)
const error = ref('')
const hint = ref('')

/** 只在内存中保存防伪串。新会话不沿用之前账户的文件选择。 */
function enter(session: Session) {
  setToken(session.csrf_token)
  user.value = session
  first.value = false
  hint.value = ''
}

/** 登出与会话过期都要销毁源码视图和临时位置。 */
function clearSession() {
  setToken('')
  user.value = undefined
  sessionStorage.removeItem('preview-position')
}

/** 受保护请求返回 401 时，关闭当前工作区并提示重新登录。 */
function expire() {
  clearSession()
  hint.value = '登录已过期，请重新登录'
}

/** 页面首次访问或服务恢复后，从运行中的后端核实用户身份。 */
async function restore() {
  booting.value = true
  error.value = ''
  try {
    const state = await api.setup()
    first.value = state.needs_setup
    if (state.signed_in) enter(await api.current())
    else clearSession()
  } catch (reason) {
    if (reason instanceof RequestError && reason.code === 'LOGIN_REQUIRED') clearSession()
    else error.value = messageOf(reason)
  } finally {
    booting.value = false
  }
}

/** 先注销本机会话，再清理当前标签页保存的文件定位信息。 */
async function logout() {
  try {
    await api.logout()
  } catch (reason) {
    // 连接中断时仍隐藏本地代码，提醒用户关闭浏览器中的原会话。
    if (!(reason instanceof RequestError && reason.code === 'LOGIN_REQUIRED')) {
      hint.value = '服务端注销未确认，请关闭浏览器或恢复连接后重新注销'
    }
  }
  clearSession()
}

// 页签使用浏览器历史，便于从接口页退回正在查看的文件。
function route() {
  inConsole.value = location.hash === '#api'
  document.title = (inConsole.value ? '接口联调' : '仓库工作台') + ' · 真实仓库智能缺陷定位与修复平台'
}
onMounted(() => {
  route()
  window.addEventListener('hashchange', route)
  window.addEventListener('session-expired', expire)
  restore()
})
onUnmounted(() => {
  window.removeEventListener('hashchange', route)
  window.removeEventListener('session-expired', expire)
})
</script>

<template>
  <header class="site-header">
    <div class="site-bar">
      <div class="product"><span class="brand"><CodeXml /></span><strong>真实仓库智能缺陷定位与修复平台</strong></div>
      <nav class="sections" aria-label="主导航">
        <a href="#workspace" :aria-current="!inConsole ? 'page' : undefined"><FolderGit2 />仓库工作台</a>
        <a href="#api" :aria-current="inConsole ? 'page' : undefined"><Braces />接口联调</a>
      </nav>
      <div v-if="user" class="account">
        <span class="avatar">{{ user.username[0].toUpperCase() }}</span>
        <span class="username" :title="user.username">{{ user.username }}</span>
        <small>{{ user.role === 'maintainer' ? '维护者' : '评测员' }}</small>
        <button class="icon-btn" title="退出登录" aria-label="退出登录" @click="logout"><LogOut /></button>
      </div>
    </div>
  </header>
  <ApiConsole v-if="inConsole" />
  <div v-show="!inConsole">
    <div v-if="booting" class="center-note" role="status"><RefreshCw class="spin" />正在连接本机服务</div>
    <div v-else-if="error" class="center-note" role="alert">
      {{ error }}<button class="action" @click="restore">重新连接</button>
    </div>
    <WorkspaceView v-else-if="user" :session="user" />
    <LoginPanel v-else :first="first" :hint="hint" @login="enter" @refresh="restore" />
  </div>
</template>
