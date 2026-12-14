import { globSync } from 'node:fs'
import { stat } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import type { Plugin } from 'vite'

import { type SettingControl, type Shape, fits } from '../src/settings/control.ts'
import { STORAGE_KEY } from '../src/settings/storage-key.ts'

const source = new URL('../src/', import.meta.url)
/** 同 src/settings/schema.ts 收集的两处：壳的，与应用自己的。 */
const CONTROLS = ['settings/controls/*.ts', 'setting-controls/*.ts']

/** fits 要看的那几样，写成字面量放进首帧脚本：range 带上两端与 none，其余只有种类。 */
function shapeOf(control: SettingControl): Shape {
  return control.kind === 'range'
    ? { kind: control.kind, min: control.min, max: control.max, none: control.none }
    : { kind: control.kind }
}

async function controls() {
  const files = globSync(CONTROLS, { cwd: fileURLToPath(source) })
  const modules = await Promise.all(
    files.map(async (file) => {
      const url = new URL(file, source)
      // 开发服务器会反复生成 HTML；修改过的控件不能复用 Node 的旧模块对象。
      url.searchParams.set('mtime', String((await stat(url)).mtimeMs))
      return (await import(url.href)) as { control: SettingControl }
    }),
  )
  return modules.map((module) => module.control).sort((a, b) => a.order - b.order)
}

export default function firstPaint(): Plugin {
  return {
    name: 'settings-first-paint',
    transformIndexHtml: {
      order: 'pre',
      async handler() {
        const applications = (await controls())
          .map((control) => {
            const source = Function.prototype.toString.call(control.apply)
            // 对象方法的源码没有 function 前缀，补成可独立调用的表达式。
            const method = /^(async\s+)?([A-Za-z_$][\w$]*)\s*\(/.exec(source)
            const callable =
              method && method[2] !== 'function' && method[2] !== 'async'
                ? method[1]
                  ? source.replace(/^async\s+/, 'async function ')
                  : `function ${source}`
                : source
            const key = JSON.stringify(control.key)
            // 读回的值先过 fits：与 store.load() 同一条规则，形状不配这一种旋钮就用 fallback。
            return `(${callable})(root, fits(${JSON.stringify(shapeOf(control))}, saved[${key}]) ? saved[${key}] : ${JSON.stringify(control.fallback)});`
          })
          .join('\n')
        return [
          {
            tag: 'script',
            attrs: { id: 'settings-first-paint' },
            injectTo: 'head',
            children: `(() => {
let saved;
try {
  saved = JSON.parse(localStorage.getItem(${JSON.stringify(STORAGE_KEY)}) || '{}') ?? {};
} catch {
  saved = {};
}
const root = document.documentElement;
const fits = ${Function.prototype.toString.call(fits)};
${applications}
})();`,
          },
        ]
      },
    },
  }
}
