import type { ComponentType } from 'react'

import type { PageContribution, PageMeta } from '@/shell/contribution'

type MetaModule = { meta: PageMeta }
type PageModule = { default: ComponentType }

const metaModules = import.meta.glob<MetaModule>(['./*/meta.ts', '!./_*/meta.ts'], { eager: true })
const pageModules = import.meta.glob<PageModule>(['./*/page.tsx', '!./_*/page.tsx'], {
  eager: true,
})

/** `./notes/meta.ts` → `notes` */
const folderOf = (path: string) => path.split('/')[1]

/** 按目录名归位；glob 的路径唯一，模板已由负向模式排除。 */
function byFolder<T, V>(modules: Record<string, T>, valueOf: (module: T) => V): Map<string, V> {
  return new Map(Object.entries(modules).map(([path, module]) => [folderOf(path), valueOf(module)]))
}

function metasOf(): Map<string, PageMeta> {
  return byFolder(metaModules, ({ meta }) => meta)
}

function componentsOf(): Map<string, ComponentType> {
  return byFolder(pageModules, ({ default: Component }) => Component)
}

/** meta 与 page 必须成对：少一半就是装配错误，不是"暂时没写"。 */
function assertPaired(metas: Map<string, unknown>, pages: Map<string, unknown>) {
  for (const slug of metas.keys()) {
    if (!pages.has(slug)) throw new Error(`缺 page.tsx：src/pages/${slug}/`)
  }
  for (const slug of pages.keys()) {
    if (!metas.has(slug)) throw new Error(`缺 meta.ts：src/pages/${slug}/`)
  }
}

/** order 必须唯一：重复就是两个人抢同一个位置，排序结果会随文件系统顺序漂移。 */
function sortedByOrder(metas: Map<string, PageMeta>): [string, PageMeta][] {
  const used = new Set<number>()
  for (const [slug, meta] of metas) {
    if (used.has(meta.order)) throw new Error(`order 重复：${meta.order}（${slug}）`)
    used.add(meta.order)
  }
  return [...metas.entries()].sort((a, b) => a[1].order - b[1].order)
}

function collect(): readonly PageContribution[] {
  const metas = metasOf()
  const components = componentsOf()
  assertPaired(metas, components)
  return sortedByOrder(metas).map(([slug, meta]) => ({
    slug,
    meta,
    Component: components.get(slug)!,
  }))
}

/** 唯一装配点。按 order 排序；任何不一致在模块加载阶段就抛错。 */
export const PAGES = collect()

export const FALLBACK_SLUG = PAGES[0].slug

const BY_SLUG = new Map(PAGES.map((page) => [page.slug, page]))

export function pageOf(slug: string): PageContribution {
  const page = BY_SLUG.get(slug)
  if (!page) throw new Error(`没有这一页：${slug}`)
  return page
}
