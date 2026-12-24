<script setup lang="ts">
import { ref } from 'vue'
import { ArrowRight, Eye, EyeOff, LockKeyhole, ShieldCheck, UserRound } from '@lucide/vue'
import { api, messageOf, RequestError, type Session } from '../api/workspace'

// 登录与首次建号共享表单，但普通登录不具备新建账户权限。
const props = defineProps<{ first: boolean; hint: string }>()
const emit = defineEmits<{ login: [Session]; refresh: [] }>()
const name = ref('')
const password = ref('')
const visible = ref(false)
const pending = ref(false)
const error = ref('')

/** 提交完成后立即清空输入的口令，登录错误不回显敏感内容。 */
async function submit() {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try {
    const result = await api.login({ username: name.value, password: password.value }, props.first)
    emit('login', result)
  } catch (reason) {
    if (reason instanceof RequestError && reason.code === 'ALREADY_CONFIGURED') emit('refresh')
    else error.value = messageOf(reason)
  } finally {
    pending.value = false
    password.value = ''
  }
}
</script>

<template>
  <main class="welcome">
    <div class="welcome-panel">
      <!-- 装饰图表示一个固定版本中的文件与代码行，不展示虚构的运行数据。 -->
      <div class="illustration" aria-hidden="true">
        <svg viewBox="0 0 400 300" fill="none">
          <defs>
            <pattern id="dot-pattern" width="18" height="18" patternUnits="userSpaceOnUse">
              <circle cx="2" cy="2" r="1" fill="#90b7fc" opacity=".3" />
            </pattern>
            <linearGradient id="sheet" x1="0" y1="0" x2="1" y2="1">
              <stop stop-color="#487be0" /><stop offset="1" stop-color="#234ea9" />
            </linearGradient>
            <linearGradient id="fg" x1="0" y1="0" x2="1" y2="1">
              <stop stop-color="#ffffff" /><stop offset="1" stop-color="#c7dcff" />
            </linearGradient>
          </defs>
          <rect width="400" height="300" fill="url(#dot-pattern)" />
          <g stroke="#84b2ff" stroke-width="1.3" stroke-dasharray="4 5" opacity=".8">
            <path d="M42 112H90L136 66M266 220L305 259H362M60 239H111L146 204M294 122L351 65H388" />
          </g>
          <g fill="#73e4da" stroke="#193e84" stroke-width="3">
            <circle cx="42" cy="112" r="6"/><circle cx="60" cy="239" r="6"/><circle cx="362" cy="259" r="6"/>
          </g>
          <g transform="translate(196 146) rotate(-10)">
            <rect x="-83" y="-112" width="173" height="207" rx="15" fill="#214587" stroke="#5485dc" />
            <rect x="-67" y="-97" width="173" height="207" rx="15" fill="url(#sheet)" stroke="#8ab7ff" />
            <rect x="-51" y="-82" width="173" height="207" rx="15" fill="url(#fg)" />
            <rect x="-32" y="-60" width="36" height="37" rx="7" fill="#2456bc"/>
            <path d="M-20 -48L-26 -42L-20 -36M-9 -48L-3 -42L-9 -36M-12 -51L-17 -33" stroke="#fff" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" />
            <path d="M22 -48H72M22 -35H50M-28 -3H41M-8 38H58M15 58H86M-8 78H42M-28 98H15" stroke="#94b2e5" stroke-width="6" stroke-linecap="round" />
            <rect x="-40" y="8" width="152" height="20" rx="4" fill="#b4d3ff" />
            <path d="M-24 18H7M17 18H58" stroke="#285ba6" stroke-width="6" stroke-linecap="round" />
            <path d="M70 18H85" stroke="#0a978d" stroke-width="6" stroke-linecap="round" />
          </g>
          <g transform="translate(69 138)">
            <rect width="65" height="65" rx="17" fill="#163469" stroke="#76a9fb" stroke-width="1.5" />
            <g stroke="#73e4da" stroke-width="3"><circle cx="22" cy="18" r="5"/><circle cx="44" cy="21" r="5"/><circle cx="22" cy="47" r="5"/><path d="M22 23V42M44 26C44 41 25 31 22 42"/></g>
          </g>
        </svg>
        <strong>仓库工作台</strong>
        <p>固定 Git 提交，按模块浏览 Python 源码。</p>
      </div>
      <form class="login" @submit.prevent="submit">
        <h1>{{ first ? '创建本机维护者' : '登录工作台' }}</h1>
        <p>{{ first ? '首次使用，请设置本机账号和口令。' : '使用此电脑上的平台账户继续。' }}</p>
        <label class="field">
          用户名
          <span class="input-box">
            <UserRound />
            <input v-model.trim="name" required maxlength="64" pattern="[a-zA-Z0-9_\-]+" autocomplete="username"
              placeholder="字母、数字、下划线或短横线" />
          </span>
        </label>
        <label class="field" for="local-password">口令</label>
        <div class="input-box">
          <LockKeyhole />
          <input id="local-password" v-model="password" :type="visible ? 'text' : 'password'"
            :autocomplete="first ? 'new-password' : 'current-password'" required minlength="8" maxlength="256"
            :placeholder="first ? '至少 8 个字符' : '请输入口令'" />
          <button class="icon-btn" type="button" :aria-label="visible ? '隐藏口令' : '显示口令'" @click="visible = !visible">
            <EyeOff v-if="visible" /><Eye v-else />
          </button>
        </div>
        <div v-if="error || hint" class="login-notice" role="alert">{{ error || hint }}</div>
        <button class="primary action" :disabled="pending" type="submit">
          {{ pending ? '正在验证…' : first ? '创建并进入工作台' : '登录' }} <ArrowRight />
        </button>
        <div class="local-note"><ShieldCheck /> 本机验证，无需 GitHub 账号</div>
      </form>
    </div>
  </main>
</template>
