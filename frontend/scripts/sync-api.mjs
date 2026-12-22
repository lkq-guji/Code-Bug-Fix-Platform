/** 从同一份 FastAPI 契约生成前端数据模型，无需启动后端或创建数据库。 */
import { execFileSync } from 'node:child_process'
import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import openapiTS, { astToString } from 'openapi-typescript'

// 使用仓库自己的解释器，避免受系统 Python 版本或当前工作路径影响。
const backend = new URL('../../backend/', import.meta.url)
const executable = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const python = fileURLToPath(new URL(executable, backend))
const output = new URL('../src/api/schema.d.ts', import.meta.url)
const spec = JSON.parse(execFileSync(python, [
  '-c', 'import json; from app.main import app; print(json.dumps(app.openapi()))',
], { cwd: backend, encoding: 'utf8', maxBuffer: 4 * 1024 * 1024 }))

// 只输出共享数据结构。路由列表由运行中的 /openapi.json 提供。
const nodes = await openapiTS({ openapi: spec.openapi, info: spec.info, paths: {}, components: spec.components })
const content = '/** 由 npm run api:sync 从后端模型生成。请在 Python 契约中修改字段。 */\n' + astToString(nodes)
if (process.argv.includes('--check')) {
  // 在本地检查模型漂移时不改动受版本控制的文件。
  if (readFileSync(output, 'utf8').replaceAll('\r\n', '\n') !== content) {
    throw new Error('前后端类型不同步，请运行 npm run api:sync')
  }
} else {
  writeFileSync(output, content)
}
