/**
 * 已提交的 ../browser 是这份源码的构建结果：重新构建到临时目录，逐字节比较。
 *
 * 页面随 wheel 分发，安装者打开页面不需要 Node 与 node_modules；比较保证分发的页面没有落后于源码。
 * Vite 的输出文件名带内容哈希，同一源码与锁定依赖得出同一组文件。
 *
 * 六个 web 拷走的是同一份（来源 src/hypermorph/frontend-baseline），所以名字从所在目录读出，不写死。
 * 拷进 src/ 的副本有没有被改过，不在这里核对：vendored.json 由 web 自带的 scripts/vendor.mjs 写出，
 * 也由它核对（node scripts/vendor.mjs . --check，完整检查的页面车道调用）。
 */
import { mkdir, mkdtemp, readdir, readFile, rm } from 'node:fs/promises'
import { basename, dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'vite-plus'

const root = dirname(fileURLToPath(import.meta.url))
const committed = resolve(root, '../browser')

// 六个 web 都在项目下第五层（src/hypermorph/<examples|workbench>/<名字>/web），临时产物放在项目的 tmp/ 下。
const scratch = resolve(root, '../../../../../tmp')
await mkdir(scratch, { recursive: true })
const fresh = await mkdtemp(join(scratch, `${basename(dirname(root))}-browser-`))
try {
  await build({ root, logLevel: 'warn', build: { outDir: fresh, emptyOutDir: true } })
  const expected = (await readdir(committed)).sort()
  const built = (await readdir(fresh)).sort()
  if (expected.join('\n') !== built.join('\n')) {
    throw new Error(
      `browser/ holds ${expected.join(', ')} but a fresh build gives ${built.join(', ')}; run pnpm build`,
    )
  }
  for (const name of expected) {
    if (!(await readFile(join(committed, name))).equals(await readFile(join(fresh, name)))) {
      throw new Error(`browser/${name} differs from a fresh build; run pnpm build`)
    }
  }
} finally {
  await rm(fresh, { recursive: true, force: true })
}
