import { defineConfig, devices } from '@playwright/test'

import { PORT } from './e2e/serve.ts'

const BASE_URL = `http://[::1]:${PORT}`

// 服务由 e2e/serve.ts 起：临时目录里的守护进程，::1 上的固定端口（理由写在那份文件里）。测试领真 kernel，一个 worker。
export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 60_000,
  globalTimeout: 180_000,
  expect: { timeout: 5_000 },
  reporter: 'list',
  use: {
    baseURL: BASE_URL,
    viewport: { width: 1440, height: 900 },
    actionTimeout: 5_000,
    navigationTimeout: 10_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'node e2e/serve.ts',
    url: `${BASE_URL}/inspector/`,
    reuseExistingServer: false,
    timeout: 30_000,
    gracefulShutdown: { signal: 'SIGINT', timeout: 10_000 },
    stdout: 'pipe',
    stderr: 'pipe',
  },
})
