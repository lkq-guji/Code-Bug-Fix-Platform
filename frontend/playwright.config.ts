/** 验收使用独立端口、临时账户和数据库。拒绝借用正在运行的开发服务。 */
import { randomUUID } from 'node:crypto'
import { mkdirSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig } from '@playwright/test'

const backend = fileURLToPath(new URL('../backend/', import.meta.url))
const python = process.platform === 'win32' ? '.venv\\Scripts\\python.exe' : '.venv/bin/python'
const sandbox = join(tmpdir(), 'codefix-browser-' + randomUUID())
const apiPort = process.env.EXPERIENCE_TEST ? 18081 : process.env.REPAIR_TEST ? 18079 : 18078
const uiPort = process.env.EXPERIENCE_TEST ? 15181 : process.env.REPAIR_TEST ? 15180 : 15179
const service = 'http://127.0.0.1:'+apiPort
const baseURL = 'http://127.0.0.1:'+uiPort

// 本轮选定的真实仓库只能通过本机配置的根别名访问。
const experience = !!process.env.EXPERIENCE_TEST
const repair = !!process.env.REPAIR_TEST
// 使用一次性目录，绝不在日常仓库里演示自动建仓。
if (process.env.PLAIN_TEST && !process.env.PLAIN_TEST_ROOT) {
  const root = join(sandbox, 'projects')
  const folder = join(root,'我的计算器')
  mkdirSync(folder,{recursive:true})
  for (let n=0; n<40; n++) mkdirSync(join(root,'演示项目-'+n))
  writeFileSync(join(folder,'main.py'), 'def add(a,b):\n    return a-b\n')
  writeFileSync(join(folder,'.env'),'do-not-commit')
  writeFileSync(join(root,'runner.json'),JSON.stringify({
    roots:{course:root},profiles:{pytest:{python:join(backend,python),pytest_args:['-q','tests']}}
  }))
  process.env.PLAIN_TEST_ROOT=root
}
const plainRoot = process.env.PLAIN_TEST ? process.env.PLAIN_TEST_ROOT : undefined
const sampleRoot = plainRoot || (repair ? join(backend,'var/acceptance/repos') : fileURLToPath(new URL('../../target-repos/', import.meta.url)))
export default defineConfig({
  testDir: './tests',
  outputDir: join(sandbox, 'results'),
  testMatch: plainRoot ? 'plain.spec.ts' : experience ? 'experience.spec.ts' : repair ? 'repair.spec.ts' : 'workspace.spec.ts',
  workers: 1,
  timeout: 60000,
  reporter: 'list',
  use: {
    actionTimeout: 35000,
    baseURL,
    channel: process.env.TEST_BROWSER || (process.platform === 'win32' ? 'msedge' : 'chromium'),
    viewport: { width: 1366, height: 860 },
  },
  webServer: [
    {
      cwd: backend,
      command: python + ' -m uvicorn app.main:app --host 127.0.0.1 --port '+apiPort+' --log-level warning',
      url: service + '/api/v1/health',
      reuseExistingServer: false,
      env: {
        PLATFORM_LOCAL_WORKSPACE: 'true',
        PLATFORM_RUNNER_CONFIG: plainRoot ? join(plainRoot,'runner.json') : experience ? join(backend,'var/runner/config.json') : repair ? join(backend,'var/acceptance/config.json') : join(sandbox,'unused.json'),
        PLATFORM_RUNNER_DATA_DIR: join(sandbox, 'runtime'),
        PLATFORM_DB_PATH: join(sandbox, 'platform.sqlite3'),
        PLATFORM_ACCOUNTS_PATH: join(sandbox, 'accounts.json'),
        PLATFORM_ROOTS: JSON.stringify({ course: sampleRoot }),
      },
    },
    {
      command: 'node node_modules/vite/bin/vite.js --host 127.0.0.1 --port '+uiPort+' --strictPort',
      url: baseURL,
      reuseExistingServer: false,
      env: { VITE_API_TARGET: service },
    },
  ],
})
