// 页面构建到 ../browser，由守护者的门（loommux/door/app.py）在 /assets/ 下与对象协议同源发出；构建产物不进 Git，just web 现场构建。
// SDK 的两个 JavaScript 包随 hypermorph 包分发、不在 npm 上：just web 建的符号链接 ./hypermorph 指向已安装包的 javascript/，
// 别名经过它，页面工程不写死 workbench 里的目录层级。
import { realpathSync } from 'node:fs'
import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, lazyPlugins, searchForWorkspaceRoot } from 'vite-plus'

// lint 与格式的规则、逻辑的测试在哪里找、开发服务器怎样看出文件变了，拷自 showhouse，一字不改；这里只接上 loommux 多出来的。不引用它的
// run：那一项让 Vite+ 记着门禁每一步的通过，而这里有几步读的东西它看不见，页面的通过只由 docparts 记（docs/explanation/testing.rst 的
// “通过各记各的”）。
import { fmt, lint, test, watch } from './toolchain.ts'
// 首帧脚本（拷自 showhouse）：在 React 挂载之前把记住的主题与排版设置写到根元素上，深色页面打开时不先闪白。
import firstPaint from './vite-plugins/first-paint.ts'

const DAEMON = 'http://127.0.0.1:8812'

const local = (path: string) => fileURLToPath(new URL(path, import.meta.url))

// SDK 渲染组件的副本随来源整体替换，照来源的样子留着；browser/ 是构建产物；*.generated.* 由 just generated 从领域类写出，
// 格式归生成器（Python 的测试按字节核对它们）。这几样都不归这里的 lint 与格式管。
const NOT_OURS = ['src/components/live/**', 'browser/**', '**/*.generated.*']

export default defineConfig({
  fmt: { ...fmt, ignorePatterns: [...NOT_OURS, 'test-results/**', 'playwright-report/**'] },
  lint: { ...lint, ignorePatterns: [...lint.ignorePatterns, ...NOT_OURS] },
  test,
  plugins: lazyPlugins(() => [firstPaint(), react(), tailwindcss()]),
  base: '/assets/',
  // 开发时页面与协议不同源：vite 只发静态文件，对象协议与交回那一页的几条路由在守护进程上。转给开发用的那一个
  // （just serve，听 8812）：日常的 8811 上是大家正用着的 kernel，开发时按下回收，收的会是它们。
  // pnpm 的字体资源在工作区根的 node_modules，SDK 的源码在工作区之外；两者都要按真实归属放行。
  server: {
    watch,
    proxy: {
      '/object': DAEMON,
      '/objects': DAEMON,
      '/commands': DAEMON,
      '/kernels': DAEMON,
      // 页面上的地址相对于它自己（document.baseURI），开发时它在 base 之下，构建后由门在根上发出。
      '/assets/kernels': { target: DAEMON, rewrite: (path) => path.replace(/^\/assets/, '') },
    },
    fs: {
      allow: [searchForWorkspaceRoot(local('.')), realpathSync(local('./hypermorph'))],
    },
  },
  resolve: {
    alias: {
      '@': local('./src'),
      '@hypermorph/view': local('./hypermorph/view/index.js'),
      '@hypermorph/state': local('./hypermorph/state/index.js'),
    },
  },
  build: {
    outDir: '../browser',
    emptyOutDir: true,
    assetsDir: '.',
    // 页面在本机打开，体积不是考虑因素；只有一个入口，拆包拆不出首屏的收益。
    chunkSizeWarningLimit: 4096,
  },
})
