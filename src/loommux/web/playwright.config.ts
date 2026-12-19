import { defineConfig, devices } from '@playwright/test'

// 对着世界的那一层（e2e/）：页面是 vp preview 给出的构建产物（showhouse 的 02 号书《测构建产物》），对象协议由每条用例自己的世界
// 回答（e2e/test.ts）。地址绑 ::1：WSL 对没人监听的 IPv4 本机端口不回 RST，Playwright 在预览服务器起来之前探它会白等两分钟。
// 构建的 base 是 /assets/（守护者的门把页面挂在根地址、静态文件在 /assets/ 下）：预览服务器把根地址转到 /assets/，页面靠 hash
// 路由，/#/kernels 照样到得了；协议与守护者自己的路由在根上，由夹具在测试进程里接住。
const PREVIEW = 'http://[::1]:5297'

export default defineConfig({
  testDir: './e2e',
  outputDir: './test-results/world',
  fullyParallel: true,
  workers: 8,
  retries: 0,
  forbidOnly: true,
  timeout: 30_000,
  globalTimeout: 180_000,
  expect: { timeout: 5_000 },
  reporter: 'list',
  webServer: {
    command: 'pnpm exec vp preview --host ::1 --port 5297 --strictPort',
    url: `${PREVIEW}/assets/`,
    reuseExistingServer: false,
    timeout: 30_000,
  },
  use: {
    baseURL: PREVIEW,
    viewport: { width: 1440, height: 900 },
    actionTimeout: 5_000,
    navigationTimeout: 10_000,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
})
