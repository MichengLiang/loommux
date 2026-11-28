/*
 * e2e 的服务：在项目的 tmp/e2e-kernels 起一个守护进程（kernel 的工作目录就是这里），不碰日常的 8811。
 * 页面先由 pnpm e2e 构建到 ../browser，守护进程的门把它挂在根地址。
 *
 * 地址绑 ::1：WSL 对没人监听的 IPv4 本机端口不回 RST，Playwright 启动前的探活会白等两分钟；::1 当场拒绝。
 */
import { spawn } from 'node:child_process'
import { mkdirSync, rmSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

export const PORT = 18811
const WEB = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const PROJECT = resolve(WEB, '../../..')
const KERNELS = join(PROJECT, 'tmp/e2e-kernels')
// 与 justfile 同一个解释器：workbench 的共享 .venv（项目在 workbench/poc/kernel-wait）。
const PYTHON = resolve(PROJECT, '../../.venv/bin/python')

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  rmSync(KERNELS, { recursive: true, force: true })
  mkdirSync(KERNELS, { recursive: true })
  const server = spawn(
    PYTHON,
    ['-m', 'kernel_wait', 'serve', '--host', '::1', '--port', String(PORT)],
    {
      stdio: 'inherit',
      cwd: KERNELS,
    },
  )
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => server.kill('SIGINT'))
  server.on('exit', (code) => process.exit(code ?? 0))
}
