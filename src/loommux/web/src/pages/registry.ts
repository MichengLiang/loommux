import type { ComponentType } from 'react'

import type {
  DetailContribution,
  DetailMeta,
  PageContribution,
  PageMeta,
} from '@/shell/contribution'

type PageModule = { default: ComponentType }

/** 顶层页（`./runs/`）与它下面一层的详情页（`./runs/$id/`）；下划线开头的样板不收。 */
const pageMetaModules = import.meta.glob<{ meta: PageMeta }>(['./*/meta.ts', '!./_*/**'], {
  eager: true,
})
const detailMetaModules = import.meta.glob<{ meta: DetailMeta }>(['./*/$*/meta.ts', '!./_*/**'], {
  eager: true,
})
const pageModules = import.meta.glob<PageModule>(['./*/page.tsx', './*/$*/page.tsx', '!./_*/**'], {
  eager: true,
})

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

/** 详情页归属它所在的顶层目录；那个目录不是一页时是装配错误。 */
function collectDetails(pages: readonly PageContribution[]): readonly DetailContribution[] {
  const owners = new Set(pages.map((page) => page.slug))
  return [...detailMetas].map(([slug, meta]) => {
    const owner = slug.split('/')[0]
    if (!owners.has(owner)) throw new Error(`详情页没有归属的页面：src/pages/${slug}/`)
    return { slug, owner, meta, Component: components.get(slug)! }
  })
}

assertPaired()

/** 侧栏里的页，按 order 排序；任何不一致在模块加载阶段就抛错。 */
export const PAGES = collectPages()

/** 详情页：不进侧栏，打开时侧栏让 owner 当前。 */
const DETAILS = collectDetails(PAGES)

/** 路由认得的全部模式，交给 useHashRoute。 */
export const ROUTES: readonly string[] = [...PAGES, ...DETAILS].map((view) => view.slug)

export const FALLBACK_SLUG = PAGES[0].slug

/** 一个路由模式对应的视图：页头的元数据、页面组件，与侧栏里当前的那一页。 */
export type View = { meta: DetailMeta; Component: ComponentType; owner: string }

const BY_PATTERN = new Map<string, View>([
  ...PAGES.map((page): [string, View] => [page.slug, { ...page, owner: page.slug }]),
  ...DETAILS.map((detail): [string, View] => [detail.slug, detail]),
])

export function viewOf(pattern: string): View {
  const view = BY_PATTERN.get(pattern)
  if (!view) throw new Error(`没有这一页：${pattern}`)
  return view
}
