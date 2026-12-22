import type { ComponentType } from 'react'

import type {
  CurrentPage,
  DetailMeta,
  PageContribution,
  PageMeta,
  RouteParams,
} from '@/shell/contribution'
import type { HashRoute } from '@/shell/use-hash-route'

type PageModule = { default: ComponentType }

/** 顶层页（`./runs/`）与它下面各层的详情页（`./runs/$id/`、`./runs/$id/$step/`）；下划线开头的样板不收。 */
const pageMetaModules = import.meta.glob<{ meta: PageMeta }>(['./*/meta.ts', '!./_*/**'], {
  eager: true,
})
const detailMetaModules = import.meta.glob<{ meta: DetailMeta }>(
  ['./*/$*/**/meta.ts', '!./_*/**'],
  { eager: true },
)
const pageModules = import.meta.glob<PageModule>(
  ['./*/page.tsx', './*/$*/**/page.tsx', '!./_*/**'],
  { eager: true },
)

/** `./runs/meta.ts` → `runs`，`./runs/$id/meta.ts` → `runs/$id` */
const folderOf = (path: string) => path.split('/').slice(1, -1).join('/')

/** 按目录归位；glob 的路径唯一，模板已由负向模式排除。 */
function byFolder<T, V>(modules: Record<string, T>, valueOf: (module: T) => V): Map<string, V> {
  return new Map(Object.entries(modules).map(([path, module]) => [folderOf(path), valueOf(module)]))
}

const pageMetas = byFolder(pageMetaModules, ({ meta }) => meta)
const detailMetas = byFolder(detailMetaModules, ({ meta }) => meta)
const components = byFolder(pageModules, ({ default: Component }) => Component)

/** meta 与 page 必须成对：少一半就是装配错误。 */
function assertPaired() {
  const metas = new Set([...pageMetas.keys(), ...detailMetas.keys()])
  for (const slug of metas) {
    if (!components.has(slug)) throw new Error(`缺 page.tsx：src/pages/${slug}/`)
  }
  for (const slug of components.keys()) {
    if (!metas.has(slug)) throw new Error(`缺 meta.ts：src/pages/${slug}/`)
  }
}

/** order 必须唯一：重复就是两个人抢同一个位置，排序结果会随文件系统顺序漂移。 */
function sortedByOrder(pages: [string, PageMeta][]): [string, PageMeta][] {
  const used = new Set<number>()
  for (const [slug, meta] of pages) {
    if (used.has(meta.order)) throw new Error(`order 重复：${meta.order}（${slug}）`)
    used.add(meta.order)
  }
  return [...pages].sort((a, b) => a[1].order - b[1].order)
}

function collectPages(): readonly PageContribution[] {
  return sortedByOrder([...pageMetas]).map(([slug, meta]) => ({
    slug,
    meta,
    Component: components.get(slug)!,
  }))
}

/** 一页上面的各级，从顶层往下：`runs/$id/$step` → `['runs', 'runs/$id']`。 */
function ancestorsOf(slug: string): string[] {
  const parts = slug.split('/')
  return parts.slice(1).map((_, i) => parts.slice(0, i + 1).join('/'))
}

/** 每一级目录都要是一页：少了一级，面包屑那一级没有名字，也没有地方可回。 */
function assertUnbroken() {
  for (const slug of detailMetas.keys()) {
    for (const above of ancestorsOf(slug)) {
      if (!components.has(above)) {
        throw new Error(`详情页的上一级不是一页：src/pages/${slug}/ 缺 src/pages/${above}/`)
      }
    }
  }
}

assertPaired()
assertUnbroken()

/** 侧栏里的页，按 order 排序；任何不一致在模块加载阶段就抛错。 */
export const PAGES = collectPages()

/** 路由认得的全部模式，交给 useHashRoute。详情页不进侧栏。 */
export const ROUTES: readonly string[] = [...PAGES.map((page) => page.slug), ...detailMetas.keys()]

export const FALLBACK_SLUG = PAGES[0].slug

/** 一个路由对应的视图：交给页头的这一页、页签标题、页面组件，与侧栏里当前的那一页。 */
type View = {
  page: CurrentPage
  tabTitle: string
  Component: ComponentType
  owner: string
  /** 换了它就是换了一页，组合根拿它作 key：表单的草稿不带到下一条去。分栏的详情页只算到上一级，列表因此留着。 */
  identity: string
}

/** `runs/$id` 与参数合成路径 `runs/run-8f2a`；上一级的参数，下一级的地址里都有。 */
const pathOf = (pattern: string, params: RouteParams) =>
  pattern.replace(/\$([^/]+)/g, (_, name: string) => encodeURIComponent(params[name]))

const titleOf = (pattern: string, params: RouteParams) =>
  detailMetas.get(pattern)?.title(params) ?? pageMetas.get(pattern)!.title

/** addressOf 由路由给：回到上一级时，去的是离开时的那个地址。 */
export function viewOf({ pattern, params }: HashRoute, addressOf: (path: string) => string): View {
  const { header, maxWidth } = detailMetas.get(pattern) ?? pageMetas.get(pattern)!
  const above = ancestorsOf(pattern)
  const title = titleOf(pattern, params)
  const trail = above.map((level) => ({
    title: titleOf(level, params),
    href: addressOf(pathOf(level, params)),
  }))
  // 顶层页的名字每个标签都一样，不写；同时开着几条运行的第 3 步，要靠中间那几级分清。
  const records = trail.slice(1).map((level) => level.title)
  return {
    page: { title, header, maxWidth, trail },
    tabTitle: [title, ...records.toReversed()].join(' · '),
    Component: components.get(pattern)!,
    owner: pattern.split('/')[0],
    identity: pathOf(detailMetas.get(pattern)?.split ? above.at(-1)! : pattern, params),
  }
}
