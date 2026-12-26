<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { CodeXml, RefreshCw } from '@lucide/vue'
import { connect, messageOf, type Session } from './api/workspace'
import UiButton from './components/UiButton.vue'
import WorkspaceView from './views/WorkspaceView.vue'

const session = ref<Session>()
const error = ref('')
async function start() {
  error.value = ''
  try {
    session.value = await connect()
  } catch (reason) {
    error.value = messageOf(reason)
  }
}
onMounted(start)
</script>

<template>
  <header class="site-header">
    <a href="./" class="brand"><CodeXml />代码定位与修复</a>
    <div id="tools"></div>
  </header>
  <div class="workspace-route">
    <WorkspaceView v-if="session" :session="session" />
    <div v-else-if="error" class="center-note" role="alert">
      {{ error }}<UiButton @click="start">重新连接</UiButton>
    </div>
    <div v-else class="center-note" role="status"><RefreshCw class="spin" />正在连接本机服务</div>
  </div>
</template>
