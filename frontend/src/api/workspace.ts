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
export type AnalysisResult = Models['AnalysisResult']
export type AnalysisQuery = Models['AnalysisQuery']

/** 请求异常只保留服务端公开的消息、错误码和请求编号。 */
export class RequestError extends Error {
  constructor(message: string, readonly code: string, readonly requestId = '') {
    super(message)
  }
}

let csrf = ''
let connecting: Promise<Session> | undefined

/** 多个并发请求只恢复一次，避免互相覆盖 Cookie。 */
export function connect(): Promise<Session> {
  connecting ??= send<Session>('/sessions/local', 'POST').then(session => {
    csrf = session.csrf_token
    return session
  }).finally(() => { connecting = undefined })
  return connecting
}

/** 返回可读错误，服务端错误保留追踪编号供联调。 */
export function messageOf(reason: unknown): string {
  if (reason instanceof RequestError) {
    return reason.message + (reason.requestId ? ' · 请求 ' + reason.requestId.slice(0, 8) : '')
  }
  if (reason instanceof Error && ['TimeoutError','AbortError'].includes(reason.name))
    return '等待服务响应超时。操作可能仍在进行，请先刷新进度，避免重复提交。'
  return '暂时无法访问本机服务，请确认后端已启动后重试'
}

/** 只使用同源路径。自动重试由上层控制，同次写入传入相同的 key。 */
export async function send<T>(path: string, method = 'GET', body?: object, key?: string, retry = true): Promise<T> {
  const headers = new Headers()
  if (body) headers.set('Content-Type', 'application/json')
  if (csrf && method !== 'GET') headers.set('X-CSRF-Token', csrf)
  if (key) headers.set('Idempotency-Key', key)
  const response = await fetch('/api/v1' + path, {
    method, headers, credentials: 'same-origin', cache: 'no-store',
    // 首次生成模块向量可能较慢，基线采集预留更长时间。
    body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(path.endsWith('/prepare') ? 240000 : 120000),
  })
  if (response.status === 204) return undefined as T
  const result = await response.json().catch(() => {
    if ([502,503,504].includes(response.status))
      throw new RequestError('后端服务暂不可用，请确认服务已启动后刷新。','SERVICE_DOWN')
    throw new RequestError('服务返回格式异常，请确认前后端版本一致后刷新。','INVALID_RESPONSE')
  })
  if (!response.ok) {
    const error = result.error as Models['ErrorDetail'] | undefined
    // 只重试业务执行前被会话校验拦下的请求，保留原写入键。
    if (retry && !path.startsWith('/sessions') &&
        (error?.code === 'LOGIN_REQUIRED' || error?.code === 'CSRF_INVALID')) {
      await connect()
      return send<T>(path, method, body, key, false)
    }
    if (path === '/sessions/local' && response.status === 404) {
      throw new RequestError('当前后端版本过旧，请在 backend 目录重新运行 python -m app。', 'OLD_SERVICE')
    }
    throw new RequestError(error?.message || '请求失败', error?.code || 'HTTP_ERROR', result.request_id)
  }
  return result.data as T
}

// HTTP 调用集中在本文件。仓库路径只作为登记或模块确认的 JSON 字段发送。
export const api = {
  home: () => send<Workspace>('/workspace'),
  describe: (id: string) => send<Repository>('/repositories/' + id),
  register: (input: Registration, key: string) => send<Repository>('/repositories', 'POST', input, key),
  freeze: (repo: string, input: Models['CreateIndex'], key: string) =>
    send<Models['IndexReceipt']>('/repositories/' + repo + '/indexes', 'POST', input, key),
  preview: (id: string) => send<Preview>('/indexes/' + id + '/preview'),
  analyze: (id: string, query: AnalysisQuery) =>
    send<AnalysisResult>('/indexes/' + id + '/analysis', 'POST', query),
  handoff: (id: string) => send<Models['ScopeHandoff']>('/indexes/' + id + '/handoff'),
  file: (id: string, file: string) => send<FilePreview>('/indexes/' + id + '/preview/' + file),
}

export type Hit = {module:string; path:string; line:number; name:string; hits:string[]; exact:boolean; score:number; evidence:string}
export const discoverRepo = (id:string,query:string) =>
  send<{scanned:number; skipped:number; matches:Hit[]}>('/repositories/'+id+'/discover','POST',{mode:'locate',query})

export function inModule(path:string, module:string) {
  return module==='.' ? !path.includes('/') : path.startsWith(module+'/')
}

/** 弱匹配仅供浏览。已有同名函数或本目录有接近的候选时保留当前范围。 */
export function outsideHit(matches:Hit[], module:string) {
  const first = matches[0]
  const local = matches.find(m=>inModule(m.path,module))
  if (!first || first === local || local?.exact) return
  if (first.exact || (first.score >= 10 && first.score >= (local?.score ?? 0)+4)) return first
}
export const defaultExpected = '按问题描述纠正异常，保留原本正常的行为'
