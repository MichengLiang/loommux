import { defineConfig, devices } from '@playwright/test'

// 每条测试起自己的守护进程（e2e/fixtures.ts 的 daemon，baseURL 由它给）：测试之间不共用守护者的全局状态，所以可以并行。
// 8 个 worker：2026-12-01 实测 27 条 8 个 22.8 s、4 个 34.7 s，原先共用一个守护者、1 个 worker 72 s。门禁里它排在 docparts check
// 之后，不与 pytest 争机器。
export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  fullyParallel: true,
  workers: 8,
  retries: 0,
  forbidOnly: true,
  timeout: 60_000,
  globalTimeout: 180_000,
  expect: { timeout: 5_000 },
  reporter: 'list',
  use: {
    viewport: { width: 1440, height: 900 },
    actionTimeout: 5_000,
    navigationTimeout: 10_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
