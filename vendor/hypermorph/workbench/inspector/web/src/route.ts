import { useSyncExternalStore } from 'react'

/*
 * 检查器的地址：哪一页，以及对象页上打开了哪几块面板、各在哪一列（docs/explanation/matching/inspector.rst 的
 * “地址带着打开的面板”）。地址是这份状态唯一的住处：刷新不丢，一个地址可以直接落到某个对象上，宿主照着
 * 印一行能点的地址就行（docs/reference/workbench.rst 的“检查器的地址”）。
 *
 *   #/objects?open=desk-1&open=小棉&cols=0,1
 *
 * open 按打开的先后重复出现；cols 是各自的列，可以不写——印地址的人不知道读者的窗口有几列，列由页面分。
 * 写法用 hash 而不是路径：检查器可能挂在宿主的子路径下，hash 不随挂载点变。
 *
 * 壳带的 useHashRoute 只认路径的各段，会把带查询的 hash 当成认不出的片段改掉，所以检查器的组合根用这一份；
 * 壳的副本不改（showhouse 的 02 号书《导航插槽》：用不用路由库由应用定）。
 */

export type Opened = { id: string; col: number | null }

export type Route = { slug: string; open: readonly Opened[] }

const OBJECTS = 'objects'

function parse(hash: string, slugs: readonly string[], fallback: string): Route {
  const raw = hash.replace(/^#\/?/, '')
  const mark = raw.indexOf('?')
  const slug = mark === -1 ? raw : raw.slice(0, mark)
  if (!slugs.includes(slug)) return { slug: fallback, open: [] }
  const query = new URLSearchParams(mark === -1 ? '' : raw.slice(mark + 1))
  const ids = [...new Set(query.getAll('open').filter((id) => id !== ''))]
  const cols = (query.get('cols') ?? '').split(',')
  // 列与打开的个数对不上时一律不认：半份列表比没有更会误导。
  const known = cols.length === ids.length && cols.every((col) => /^\d+$/.test(col))
  return { slug, open: ids.map((id, index) => ({ id, col: known ? Number(cols[index]) : null })) }
}

/** 一个地址的 hash 部分；对象页带上打开的面板，别的页不带。 */
function hashOf(slug: string, open: readonly Opened[] = []): string {
  if (slug !== OBJECTS || open.length === 0) return `#/${slug}`
  const query = new URLSearchParams(open.map(({ id }) => ['open', id]))
  if (open.every(({ col }) => col !== null)) query.set('cols', open.map(({ col }) => col).join(','))
  return `#/${slug}?${query.toString()}`
}

let slugs: readonly string[] = []
let fallback = ''
let current: Route = { slug: '', open: [] }
// 离开对象页（去设置页）时打开的面板不丢：回来的链接与从别的页打开对象都从这里接着。
let remembered: readonly Opened[] = []
const listeners = new Set<() => void>()

function read() {
  current = parse(window.location.hash, slugs, fallback)
  if (current.slug === OBJECTS) remembered = current.open
  // 别的页问号后面那一段归那一页自己（设置页的 ?section=，壳的页内大纲读写它），认得出的页就不动它。
  if (current.slug !== OBJECTS && window.location.hash.startsWith(`#/${current.slug}?`)) return
  // 认不出的页回落到第一页时，地址也改过来：页面说一套、地址栏说另一套，复制出去就是一条会骗人的链接。
  const canonical = hashOf(current.slug, current.open)
  if (window.location.hash !== canonical && !sameHash(window.location.hash, canonical)) {
    history.replaceState(null, '', canonical)
  }
}

// 浏览器会把 hash 里的中文写成百分号编码；比较时按解码后的样子。
function sameHash(a: string, b: string): boolean {
  try {
    return decodeURIComponent(a) === decodeURIComponent(b)
  } catch {
    return false
  }
}

function sync() {
  const before = current.slug
  read()
  // 换页等于换内容：滚动归内容列（#content），停在上一页的深度上，读者会以为新页面是空的。
  if (current.slug !== before) document.getElementById('content')?.scrollTo({ top: 0 })
  for (const notify of listeners) notify()
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  // 整页只挂一个 hashchange 监听：第一个订阅者到来时挂上，最后一个离开时摘下，挂与摘的是模块里同一个 sync。
  if (listeners.size === 1) window.addEventListener('hashchange', sync)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) window.removeEventListener('hashchange', sync)
  }
}

/** 记下页面清单（整页只有一份），读出此刻的地址。组合根在模块加载时调一次。 */
export function configureRoute(pageSlugs: readonly string[], pageFallback: string) {
  slugs = pageSlugs
  fallback = pageFallback
  read()
}

/** 页面的地址状态。 */
export function useRoute(): Route {
  return useSyncExternalStore(subscribe, () => current)
}

/** 对象页上打开的面板（组合根已经用 useRoute 记下了页面清单）。 */
export function useOpen(): readonly Opened[] {
  return useSyncExternalStore(subscribe, () => current).open
}

/**
 * 改打开的面板。在对象页上只是换掉地址（replaceState：开关一块面板不是一次导航，不多一条历史）；从别的页打开
 * 一个对象是一次导航，回到对象页。
 */
export function setOpen(open: readonly Opened[]) {
  const hash = hashOf(OBJECTS, open)
  remembered = open
  if (current.slug !== OBJECTS) {
    window.location.hash = hash
    return
  }
  history.replaceState(null, '', hash)
  current = { slug: OBJECTS, open }
  for (const notify of listeners) notify()
}

/** 打开或关闭一个对象的面板；新打开的还没有列，由对象页分。在别的页上按，回到对象页并打开它。 */
export function toggle(id: string) {
  const open = remembered
  const opened = open.some((item) => item.id === id)
  if (opened && current.slug !== OBJECTS) return setOpen(open)
  setOpen(opened ? open.filter((item) => item.id !== id) : [...open, { id, col: null }])
}

/** 回到对象页的地址：带着离开时打开的面板。 */
export function objectsHash(): string {
  return hashOf(OBJECTS, remembered)
}

/** 对象页上开着（或离开时开着）的面板：侧栏目录在任何一页都照它标出打开的那几项。 */
export function openedObjects(): readonly Opened[] {
  return remembered
}
