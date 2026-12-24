/** 从真实页面验证代理、快照、结构预览和会话边界，无需启动 TiTiler 或执行目标代码。 */
import { randomUUID } from 'node:crypto'
import { readFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import type { components } from '../src/api/schema'

test('登记固定提交，桌面和窄屏均能跳转到真实函数并恢复位置', async ({ page }) => {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  const button = (name: string) => page.getByRole('button', { name, exact: true })
  const source = page.locator('.cm-activeLine')
  const revision = '26a4b4537b0b4c365a9fa4a70a2f19ea0dde71fe'

  // 必须命中空的临时账户库，绝不在现有开发账户上进行测试。
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '创建本机维护者' })).toBeVisible()
  await page.getByLabel('用户名').fill('demo')
  await page.locator('#local-password').fill(randomUUID())
  await button('创建并进入工作台').click()
  await expect(page.locator('.entry-form')).toBeVisible()

  // 错误请求留在表单，方便订正路径。示例走与普通登记相同的业务接口。
  await page.getByPlaceholder('例如 titiler 或 examples/shop').fill('../outside')
  await button('登记并选择模块').click()
  await expect(page.getByRole('alert')).toContainText('相对目录')
  const sample = button('登记 TiTiler 示例')
  await expect(sample, '请按 README 准备同级 target-repos/titiler 的固定版本').toBeVisible()
  await sample.click()
  await expect(page.locator('.commit-ref code')).toHaveText(revision)
  await expect(page.locator('.chosen')).toHaveText('src/titiler/core/titiler/core')
  await expect(page.locator('.selection select')).toHaveValue('titiler_rendering')
  await button('冻结范围并预览').click()
  await expect(page.locator('.preview-status')).toContainText('23 个解析成功')
  await expect(page.locator('.preview-status')).toContainText('完整索引待接入')

  // 点击定义后核对编辑器里实际高亮的源码，不能只检查底部的数字。
  await page.locator('button.leaf').filter({ hasText: 'utils.py' }).first().click()
  await page.locator('.symbol-row').filter({ hasText: 'render_image' }).click()
  await expect(source).toContainText('def render_image(')
  await expect(page.locator('.cursor')).toHaveText('第 59 行')
  await expect(page.locator('.cm-content')).toHaveAttribute('contenteditable', 'false')
  await page.reload()
  await expect(source).toContainText('def render_image(')
  await button('查看范围').click()
  await expect(page.getByRole('dialog')).toContainText(revision)
  // 核对浏览器实际下载的文件，禁止把源码、账号、测试路径或绝对目录交给执行器。
  const downloaded = page.waitForEvent('download')
  await button('导出联调清单').click()
  const path = await (await downloaded).path()
  const manifest: components['schemas']['ScopeHandoff'] = JSON.parse(await readFile(path, 'utf8'))
  expect(Object.keys(manifest).sort()).toEqual(['allowed_paths', 'module', 'profile', 'snapshot'])
  expect(manifest.snapshot.revision).toBe(revision)
  expect(manifest.module).toBe('src/titiler/core/titiler/core')
  expect(manifest.profile).toBe('titiler_rendering')
  expect(manifest.allowed_paths).toHaveLength(23)
  expect(manifest.allowed_paths.every(name => name.startsWith(manifest.module + '/') && name.endsWith('.py'))).toBe(true)
  await button('关闭范围详情').click()
  await page.getByRole('link', { name: '接口联调' }).click()
  await expect(page.locator('.list button')).toHaveCount(15)
  await page.getByRole('link', { name: '仓库工作台' }).click()

  // 切换到手机宽度后，行号栏不得遮住行首，文件目录和结构也要能独立操作。
  await page.setViewportSize({ width: 375, height: 812 })
  await button('结构').click()
  await page.locator('.symbol-row').filter({ hasText: 'bounds_to_geometry' }).click()
  await expect(page.locator('.cursor')).toHaveText('第 134 行')
  await expect(source).toContainText('def bounds_to_geometry(')
  await expect.poll(() => page.evaluate(() => {
    const first = document.querySelector('.cm-activeLine span')
    const gutter = document.querySelector('.cm-gutters')
    return !!first && !!gutter && first.getBoundingClientRect().left >= gutter.getBoundingClientRect().right
      && document.documentElement.scrollWidth <= innerWidth
  })).toBe(true)
  await button('目录').click()
  await page.getByRole('textbox', { name: '筛选文件', exact: true }).fill('test_rendering.py')
  await page.locator('button.leaf').filter({ hasText: 'test_rendering.py' }).click()
  await expect(page.locator('.file-path')).toHaveText('src/titiler/core/tests/test_rendering.py')
  await button('退出登录').click()
  await expect(button('登录')).toBeVisible()
  await expect(page.locator('.cm-editor')).toHaveCount(0)
  expect(await page.evaluate(() => sessionStorage.getItem('preview-position'))).toBeNull()
  expect(errors).toEqual([])
})
