import type { components } from './schema'

// 业务数据与 FastAPI 导出的类型同步，避免前后端各自维护字段列表。
type Models = components['schemas']
export type Session = Models['SessionInfo']
export type Workspace = Models['Workspace']
export type Repository = Models['RepositoryView']
export type Registration = Models['RegisterRepository']
export type Preview = Models['Preview']
export type SourceEntry = Models['SourceEntry']
export type FilePreview = Models['FilePreview']
export type Definition = Models['Definition']

/** 请求异常只保留服务端公开的消息、错误码和请求编号。 */
export class RequestError extends Error {
  constructor(message: string, readonly code: string, readonly requestId = '') {
    super(message)
  }
}

/** 登录凭据由浏览器 HttpOnly Cookie 承载，防伪串仅在当前页面内存中保存。 */
let csrf = ''
/** 登录与恢复时替换请求令牌，退出时传空串清理。 */
export function setToken(value: string) { csrf = value }

/** 返回可读错误，服务端错误保留追踪编号供联调。 */
export function messageOf(reason: unknown): string {
  if (reason instanceof RequestError) {
    return reason.message + (reason.requestId ? ' · 请求 ' + reason.requestId.slice(0, 8) : '')
  }
  return '暂时无法访问本机服务，请确认后端已启动后重试'
}

/** 只使用同源路径。自动重试由上层控制，同次写入传入相同的 key。 */
async function send<T>(path: string, method = 'GET', body?: object, key?: string): Promise<T> {
  const headers = new Headers()
  if (body) headers.set('Content-Type', 'application/json')
  if (csrf && method !== 'GET') headers.set('X-CSRF-Token', csrf)
  if (key) headers.set('Idempotency-Key', key)
  const response = await fetch('/api/v1' + path, {
    method, headers, credentials: 'same-origin', cache: 'no-store',
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(30000),
  })
  if (response.status === 204) return undefined as T
  const result = await response.json()
  if (!response.ok) {
    const error = result.error as Models['ErrorDetail'] | undefined
    // 普通登录失败仍停留在表单，工作区会话过期后清空受保护页面。
    if (response.status === 401 && !path.startsWith('/sessions')) {
      window.dispatchEvent(new Event('session-expired'))
    }
    throw new RequestError(error?.message || '请求失败', error?.code || 'HTTP_ERROR', result.request_id)
  }
  return result.data as T
}

// HTTP 调用集中在本文件。仓库路径只作为登记或模块确认的 JSON 字段发送。
export const api = {
  setup: () => send<Models['SetupState']>('/sessions/setup'),
  current: () => send<Session>('/sessions/current'),
  login: (input: Models['Credentials'], first: boolean) =>
    send<Session>(first ? '/sessions/setup' : '/sessions', 'POST', input),
  logout: () => send<void>('/sessions/current', 'DELETE'),
  home: () => send<Workspace>('/workspace'),
  describe: (id: string) => send<Repository>('/repositories/' + id),
  register: (input: Registration, key: string) => send<Repository>('/repositories', 'POST', input, key),
  freeze: (repo: string, input: Models['CreateIndex'], key: string) =>
    send<Models['IndexReceipt']>('/repositories/' + repo + '/indexes', 'POST', input, key),
  preview: (id: string) => send<Preview>('/indexes/' + id + '/preview'),
  handoff: (id: string) => send<Models['ScopeHandoff']>('/indexes/' + id + '/handoff'),
  file: (id: string, file: string) => send<FilePreview>('/indexes/' + id + '/preview/' + file),
}
