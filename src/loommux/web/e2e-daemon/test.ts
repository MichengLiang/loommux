/*
 * 接守护者的那一层（docs/explanation/testing.rst 的“页面的测试：给定状态的，与接守护者的”）：这里的 spec 都从这里导入 test。每条用例
 * 都守着的两件事（页面上没有程序错误、没有向自己的服务以外发请求）来自壳的 e2e/browser-test.ts（拷自 showhouse），这里接着它加
 * 这一层自己的夹具：守护进程。
 *
 * 每条测试在自己的临时目录里起一个守护进程，kernel 的工作目录就是那里，不碰日常的 8811 与开发用的 8812。
 *
 * 每条一个，不共用：看板的筛选、自动回收的策略、目录里排第一的 kernel 都是守护者的全局状态，共用一个守护者时一条测试的
 * 结论取决于别的测试做过什么；同一个 worker 一个也一样，只是换成同一个 worker 里的前后几条互相影响
 * （docs/explanation/testing.rst 的“门禁”）。守护者起来约 0.8 s，几个 worker 分摊。
 *
 * 地址绑 ::1：WSL 对没人监听的 IPv4 本机端口不回 RST，连错了要白等两分钟；::1 当场拒绝。端口给 0，守护进程开始听以后
 * 由 --announce 报出实际地址。页面由 pnpm e2e:daemon 先构建到 ../browser，守护进程的门把它挂在根地址。
 *
 * 这些值写在临时目录里的 .loommux/config.py，再 --config 点名：serve 的值只从配置目录来，往上找会找到 loommux 自己那一份
 * （开发用，听 8812，docs/explanation/config.rst 的“找到它”）。
 */
import { spawn } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { createInterface } from 'node:readline'
import { fileURLToPath } from 'node:url'

import type { ConsoleMessage } from '@playwright/test'

import { test as base, expect } from '../e2e/browser-test.ts'

export { expect }

/**
 * 守护者的接口：对象协议与交回那一页的路由（vite.config.ts 的 server.proxy 是同一组）。它们回答 4xx、用例掐断请求、
 * 守护者停了的时候，浏览器自己往控制台写一行“Failed to load resource”，来源是接口的地址；页面已经接住并画了出来，不是程序错误。
 */
const OWN_INTERFACE = /^\/(?:objects?|commands|kernels)(?:\/|$)/
const isInterfaceFailure = (message: ConsoleMessage) => {
  const { url } = message.location()
  return URL.canParse(url) && OWN_INTERFACE.test(new URL(url).pathname)
}

const WEB = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const PROJECT = resolve(WEB, '../../..')
const KERNELS = join(PROJECT, 'tmp/e2e-kernels')
// 与 justfile 同一个解释器：workbench 的共享 .venv（项目在 workbench/projects/loommux）。
const PYTHON = resolve(PROJECT, '../../.venv/bin/python')
// 等它报出地址、等它收完 kernel 退出：只防挂住，正常各一秒上下。
const START_MS = 30_000
const STOP_MS = 20_000

/** 这条测试自己的守护进程：它的地址，让它停下（Ctrl+C），停下再在同一个地址起来。 */
type Daemon = URL & { stop: () => Promise<void>; restart: () => Promise<void> }

/** 在 cwd 里起一个，听在 port（0 是随便哪个），等它报出地址。 */
async function launch(cwd: string, port: string) {
  const config = join(cwd, '.loommux')
  mkdirSync(config, { recursive: true })
  writeFileSync(join(config, 'config.py'), `host = "::1"\nport = ${port}\nlog_dir = None\n`)
  const server = spawn(PYTHON, ['-m', 'loommux', 'serve', '--config', config, '--announce'], {
    cwd,
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  // 它说的话先收着：几个 worker 各起几十个守护进程，原样转到终端会淹没测试报告；起不来时随错误交出去。
  let said = ''
  server.stderr.on('data', (chunk: Buffer) => {
    said = (said + chunk.toString()).slice(-4000)
  })
  const exited = new Promise<number | null>((done) => server.once('exit', done))
  const stop = async () => {
    // Ctrl+C：守护进程先收掉它领的全部 kernel，再关网络。
    server.kill('SIGINT')
    const stopped = await Promise.race([
      exited.then(() => true),
      new Promise((done) => setTimeout(() => done(false), STOP_MS)),
    ])
    if (!stopped) server.kill('SIGKILL')
  }
  try {
    const address = await new Promise<string>((ready, failed) => {
      const timer = setTimeout(
        () => failed(new Error(`守护进程 ${START_MS} ms 没有报出地址：\n${said}`)),
        START_MS,
      )
      createInterface({ input: server.stdout }).once('line', (line) => {
        clearTimeout(timer)
        ready(line.trim())
      })
      void exited.then((code) =>
        failed(new Error(`守护进程还没报出地址就以 ${code} 退出：\n${said}`)),
      )
    })
    return { url: new URL(address), stop }
  } catch (error) {
    await stop()
    throw error
  }
}

export const test = base.extend<{ daemon: Daemon }>({
  // oxlint-disable-next-line no-empty-pattern
  writtenByBrowser: async ({}, provide) => provide(isInterfaceFailure),
  daemon: [
    // Playwright 从第一个参数的解构认出这个夹具依赖谁：不依赖别的夹具，就写空的解构（它的文档也这样写）。
    // oxlint-disable-next-line no-empty-pattern
    async ({}, provide) => {
      mkdirSync(KERNELS, { recursive: true })
      const cwd = mkdtempSync(join(KERNELS, 'daemon-'))
      try {
        let running = await launch(cwd, '0')
        const { url } = running
        const stop = () => running.stop()
        const restart = async () => {
          await stop()
          running = await launch(cwd, url.port)
        }
        try {
          await provide(Object.assign(new URL(url), { stop, restart }))
        } finally {
          await stop()
        }
      } finally {
        rmSync(cwd, { recursive: true, force: true })
      }
    },
    { auto: true },
  ],
  baseURL: async ({ daemon }, provide) => provide(daemon.origin),
})
