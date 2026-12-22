// 页面构建为提交进仓库的静态资源（../browser），安装 wheel 的人不需要 Node，
// Workbench.serve() 直接给出检查器；维护检查重新构建并比较（check-build.mjs，由 scripts/gate/check.py 调用）。
// SDK 的两个 JavaScript 包按源码引用：它们是同一仓库里的维护源码，不是发布到
// 注册表的依赖。
import { fileURLToPath, URL } from 'node:url'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig, lazyPlugins } from 'vite-plus'

// lint 与格式的规则、逻辑的测试在哪里找，拷自前端基线。不引用它的 run：那一项让 Vite+ 记着每一步的通过，而它只看得见这个 pnpm
// 工作区以内的文件，浏览器测试读的 Python 源码不在里面；页面的通过只由仓库的门禁记（maintenance/testing.rst 的“缓存”）。
import { fmt, lint, test } from './toolchain.ts'
// 首帧脚本（拷自 showhouse）：在 React 挂载之前把记住的主题与排版设置写到根元素上，深色页面打开时不先闪白。
import firstPaint from './vite-plugins/first-paint.ts'

const local = (path: string) => fileURLToPath(new URL(path, import.meta.url))

export default defineConfig({
  fmt,
  lint,
  test,
  plugins: lazyPlugins(() => [firstPaint(), react(), tailwindcss()]),
  // 相对路径：页面挂在哪里，资源就在它旁边找。嵌进别人宿主时检查器可以挂在 /console 这样的
  // 子路径下，根路径留给宿主（见 hypermorph.http.application.create_app 的 inspector）。
  base: './',
  resolve: {
    alias: {
      '@': local('./src'),
      '@hypermorph/view': local('../../../javascript/view/index.js'),
      '@hypermorph/state': local('../../../javascript/state/index.js'),
    },
  },
  build: {
    outDir: '../browser',
    emptyOutDir: true,
    assetsDir: '.',
    // 页面随 wheel 分发、在本机打开，体积不是考虑因素；只有一块屏幕，拆包也拆不出什么。提醒放到 1 MB，检查输出里就不留一句不需要处理的警告。
    chunkSizeWarningLimit: 1024,
    rolldownOptions: {
      output: {
        // 标了文法的文字由 shiki 按需加载每种文法与主题（几百个小块，随包提交）。小块要用打包器的运行时助手与首屏的依赖；
        // 它们默认留在入口里，入口随每一处应用代码改动换哈希，引用它的小块也跟着换名，一次改动在 browser/ 里留下几十个
        // 删了又加的文件。首屏的依赖收进 vendor：它只在依赖升级时才变，小块从此只在 shiki 自己变时换名。有了手动分组，
        // rolldown 自己把运行时助手（__toESM、__exportAll）分进 rolldown-runtime 块，不必另写一组。vendor 只收入口静态
        // 引用到的依赖（$initial），本来按需加载的大块（例如 mermaid）照旧按需。
        codeSplitting: {
          groups: [{ name: 'vendor', test: /[\\/]node_modules[\\/]/, tags: ['$initial'] }],
        },
      },
    },
  },
})
