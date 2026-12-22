import type { components } from './schema'

/** 使用后端健康模型，避免两端独立维护字段。 */
export type HealthStatus = components['schemas']['HealthStatus']

/** 仅处理 FastAPI 生成的 OpenAPI 中本页面需要的结构。 */
interface Schema {
  $ref?: string // 共享模型的引用路径
  type?: string // 字段的基本类型
  anyOf?: Schema[] // 可选类型集合，允许包含 null
  items?: Schema // 数组元素的定义
  properties?: Record<string, Schema> // 对象字段名到定义的映射
  required?: string[] // 对象内必填字段名
  description?: string // 服务端给出的字段说明
}

/** 路径、查询、请求头和请求体字段统一使用此结构展示。 */
interface Parameter {
  name: string // 参数原名
  in: string // 请求中的位置
  required?: boolean // 调用时是否必须提供
  schema?: Schema // 参数类型与嵌套结构
  description?: string // 参数含义及限制
}

/** 同一路径的每种 HTTP 方法各有一份操作声明。 */
interface Operation {
  operationId: string // 后端操作标识，业务接口使用 api_编号
  summary?: string // 列表标题
  description?: string // 详细用途
  'x-owner'?: string // 负责开发的分组
  'x-stage'?: string // 接口接入阶段
  parameters?: Parameter[] // 请求体以外的参数
  // 仅展开 JSON 请求体，其他媒体类型通过交互文档查看。
  requestBody?: { content: { 'application/json'?: { schema: Schema } } }
  responses: Record<string, { description: string }> // HTTP 状态码与说明
}

/** 通过路径和方法定位操作，再到共享模型中解析引用。 */
interface Specification {
  paths: Record<string, Record<string, Operation>> // 路径下的各类请求方法
  components?: { schemas?: Record<string, Schema> } // 按名称登记的模型
}

/** 联调页面每行及对应的详情共用同一条接口记录。 */
export interface Endpoint {
  id: string // 课程接口编号，如 API-07
  method: string // 大写 HTTP 方法
  path: string // 保留路径参数的路由模板
  summary: string // 可检索的接口标题
  description?: string // 详情页的调用说明
  owner: string // 负责人筛选键
  stage?: string // reserved 表示预留
  parameters: Parameter[] // 合并后的请求参数
  responses: Operation['responses'] // 沿用规范声明的响应码和说明
}

// 单次请求设置超时，便于后端暂时关闭时快速重试。
async function getJson(path: string) {
  // path 是同源代理路径。绕过浏览器缓存，最多等待 8000 毫秒。
  const response = await fetch(path, {
    cache: 'no-store',
    signal: AbortSignal.timeout(8000),
  })
  // 非成功响应只向页面提供状态码，不展示原始错误正文。
  if (!response.ok) throw new Error('HTTP ' + response.status)
  return response.json()
}

/** 校验健康数据，避免错误代理返回空页面后展示错误的正常状态。 */
export async function getHealth(): Promise<HealthStatus> {
  // 从统一响应中解出健康数据，检查服务状态、版本号和表数量。
  const { data } = await getJson('/api/v1/health')
  if (data?.status !== 'ok' || data.database !== 'ok'
    || typeof data.version !== 'string' || !Number.isInteger(data.schema_version)
    || !Number.isInteger(data.table_count)) {
    throw new Error('健康检查响应缺少必要字段')
  }
  return data
}

/** 将引用类型、可空类型、列表转换成便于前后端核对的简短类型名。 */
export function describeType(schema?: Schema): string {
  // 引用取模型名，联合类型与数组递归解析，未声明类型时显示占位符。
  if (schema?.$ref) return schema.$ref.split('/').pop() || 'object'
  if (schema?.anyOf) return schema.anyOf.map(describeType).join(' | ')
  if (schema?.items) return describeType(schema.items) + '[]'
  return schema?.type || '—'
}

/** 读取接口声明，由 operationId 确定课程编号，避免在前端重复维护路由清单。 */
export async function getEndpoints(): Promise<Endpoint[]> {
  // 规范文档直接返回 OpenAPI 对象，缺少路径表时无法建立列表。
  const spec: Specification = await getJson('/openapi.json')
  if (!spec.paths) throw new Error('无法识别接口规范')
  const endpoints: Endpoint[] = []
  // 先遍历路径，再区分同一路径上的不同方法，避免漏掉同名路由。
  for (const [path, operations] of Object.entries(spec.paths)) {
    for (const [method, operation] of Object.entries(operations)) {
      // 健康检查和会话等辅助路由没有业务编号。
      const match = /^api_(\d+)$/i.exec(operation?.operationId)
      if (!match) continue
      // 复制原有参数列表，再补入请求体字段，避免更改原始参数。
      const parameters = [...(operation.parameters ?? [])]
      const body = operation.requestBody?.content['application/json']?.schema
      // 引用按模型名查找，内联定义直接读取。
      const model = body?.$ref ? spec.components?.schemas?.[describeType(body)] : body
      // 展开一级 JSON 对象，深层模型的详细类型仍可在 Swagger 中查看。
      for (const [name, schema] of Object.entries(model?.properties ?? {})) {
        parameters.push({
          name, schema, in: 'body',
          required: model?.required?.includes(name),
          description: schema.description,
        })
      }
      // 说明由后端提供，框架默认的成功提示按 HTTP 语义本地化。
      for (const [code, response] of Object.entries(operation.responses)) {
        if (response.description === 'Successful Response') {
          response.description = code === '202' ? '已受理，等待后台处理' : '请求成功'
        }
      }
      // 保留编号前导零，负责人和阶段使用后端自定义字段。
      endpoints.push({
        id: 'API-' + match[1],
        method: method.toUpperCase(),
        path,
        summary: operation.summary || operation.operationId,
        description: operation.description,
        owner: operation['x-owner'] ?? '',
        stage: operation['x-stage'],
        parameters,
        responses: operation.responses,
      })
    }
  }
  // 按课程编号排序，避免列表顺序随路由注册顺序改变。
  return endpoints.sort((a, b) => a.id.localeCompare(b.id))
}
