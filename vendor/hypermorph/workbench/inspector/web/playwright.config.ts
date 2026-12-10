import { fileURLToPath, URL } from 'node:url'
import { defineConfig, devices } from '@playwright/test'

const PORT = 18771
const BASE_URL = `http://[::1]:${PORT}`

// WSL 的未监听 IPv4 端口会丢 SYN；::1 会立即拒绝，Playwright 才能先探活再启动。
// 探活也会读代理变量，所以 e2e 脚本在进入 Playwright 前摘掉代理（不只清子服务环境）。
export default defineConfig({
  testDir: './e2e',
  testMatch: '*.spec.ts',
  outputDir: './test-results',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 20_000,
  globalTimeout: 120_000,
  expect: { timeout: 5_000 },
  reporter: 'list',
  use: {
    baseURL: BASE_URL,
    viewport: { width: 1440, height: 1000 },
    actionTimeout: 5_000,
    navigationTimeout: 10_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  // 设备预设自带 1280×720 的视口，会盖掉上面的 viewport；写在预设之后，检查器的两列版面才在 1440 上量。
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1440, height: 1000 } },
    },
  ],
  webServer: {
    // Workbench.serve() 只绑 IPv4；仓库测试宿主用同一个公开 HTTP 宿主在 ::1 打开 Counter。
    command: `python tests/support/serve_inspector_e2e.py --port ${PORT}`,
    cwd: fileURLToPath(new URL('../../../../../', import.meta.url)),
    url: BASE_URL,
    reuseExistingServer: false,
    timeout: 15_000,
    gracefulShutdown: { signal: 'SIGTERM', timeout: 5_000 },
    stdout: 'pipe',
    stderr: 'pipe',
  },
})
