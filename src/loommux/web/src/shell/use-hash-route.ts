import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useSyncExternalStore,
  type MouseEvent,
} from 'react'

import type { RouteParams } from './contribution'
import { NAV_DRAWER, NOTICE, OPEN_DIALOG } from './open-dialog'

/** 地址对上的路由：模式（`runs/$id`）与 `$` 段取到的参数。 */
export type HashRoute = { pattern: string; params: RouteParams }

/** `#/runs/run-5d07?tab=steps` 分成路径 `runs/run-5d07` 与问号后面的 `tab=steps`。 */
function split(hash: string): { path: string; query: string } {
  const text = hash.replace(/^#\/?/, '')
  const mark = text.indexOf('?')
  return mark < 0
    ? { path: text, query: '' }
    : { path: text.slice(0, mark), query: text.slice(mark + 1) }
}

const readPath = () => split(window.location.hash).path
const readQuery = () => split(window.location.hash).query

/** 一个模式对不对得上这串路径：段数相同，`$` 段收任意非空的值，其余逐字相等。 */
function matchOne(pattern: string, parts: readonly string[]): HashRoute | null {
  const segments = pattern.split('/')
  if (segments.length !== parts.length) return null
  const params: Record<string, string> = {}
  for (const [i, segment] of segments.entries()) {
    if (segment.startsWith('$') && parts[i] !== '') {
      const value = decoded(parts[i])
      if (value === null) return null
      params[segment.slice(1)] = value
    } else if (segment !== parts[i]) return null
  }
  return { pattern, params }
}

/** 地址是人能手改的：`%E0` 这样的坏编码让 decodeURIComponent 抛错，当作认不出的地址，不让渲染抛出去。 */
function decoded(part: string): string | null {
  try {
    return decodeURIComponent(part)
  } catch {
    return null
  }
}

/** `runs/run-8f2a` → `{ pattern: 'runs/$id', params: { id: 'run-8f2a' } }`；认不出的为 null。 */
function match(patterns: readonly string[], path: string): HashRoute | null {
  const parts = path.split('/')
  for (const pattern of patterns) {
    const route = matchOne(pattern, parts)
    if (route) return route
  }
  return null
}

/** 内容列滚了多深，焦点在其中哪个链接上；不在链接上是 null。 */
type Place = { depth: number; link: string | null }

/** 新打开的一页，从头看起。 */
const START: Place = { depth: 0, link: null }

/** 各页离开时的样子，按路径记，连同完整的地址。只在内存里，刷新以后从头记。 */
const left = new Map<string, Place & { hash: string }>()

/**
 * 浏览器给每一条历史一个不变的号，replaceState 改地址时也不换。新点的链接是新的一条，后退与前进回到旧的那一条。
 * 没有 Navigation API 的浏览器里是 undefined，后退就从顶上看起。
 */
const readEntry = () => window.navigation?.currentEntry?.key

/** 各条历史离开时的样子。 */
const places = new Map<string, Place>()
let entry = readEntry()

/** 换页的次数与这一次该停在哪里，由 land 写下。 */
let landings = 0
let place = START
/** 这一次换的是不是另一页。链接只换了问号后面的，还是这一页，它没有重画。 */
let moved = false
const readLandings = () => landings

const content = () => document.getElementById('content')

/** 链接记它的地址：回来时那一页是重新画的，元素不是原来的那一个。 */
const readPlace = (): Place => ({
  depth: content()?.scrollTop ?? 0,
  link: document.activeElement?.closest('#content a')?.getAttribute('href') ?? null,
})

/** 按下的那一样还在不在：提示条里的随即收走，已经没有了的落在 body。 */
const isKept = (pressed: Element | null) =>
  pressed !== null && pressed !== document.body && !pressed.closest(NOTICE)

/**
 * 换了一页，焦点跟过去：回去的到离开时的那个链接，新打开的到标题（showhouse 的 02 号书 :ref:`换页以后的焦点`）。新页自己
 * 安排过的不抢；对话框与抽屉开着时，关上它们的那一刻另有安排；还是这一页、按下的也还在时，焦点就在它身上。
 */
function focusArrival() {
  const main = content()
  if (!main) return
  const active = document.activeElement
  if (active?.closest(`#content, ${OPEN_DIALOG}, ${NAV_DRAWER}`)) return
  if (!moved && isKept(active)) return
  const link = [...main.querySelectorAll<HTMLAnchorElement>('a[href]')].find(
    (node) => node.getAttribute('href') === place.link,
  )
  const title = main.querySelector('h1')
  if (title) title.tabIndex = -1
  // 深度已经停好，聚焦不再带着它滚。
  ;(link ?? title)?.focus({ preventScroll: true })
}

let climbing = false

/**
 * 面包屑点下去时说一声：这是回到上一级，停在离开时的地方。没有搜索词时，侧栏的链接去的是同一个地址，而那是重新打开
 * 这一页，从顶上看起，只看地址分不出来。
 */
export function climb(event: MouseEvent) {
  climbing = !event.ctrlKey && !event.metaKey && !event.shiftKey
}

/**
 * 换页的那一刻：记下离开的那一页，再定新页停在哪里。后退与前进回到那一条历史离开时的样子，面包屑回到上一级离开时的
 * 样子；其余从头看起（showhouse 的 02 号书 :ref:`滚动归属`）。
 */
function land({ oldURL }: HashChangeEvent) {
  const { hash } = new URL(oldURL)
  const leaving = readPlace()
  left.set(split(hash).path, { hash, ...leaving })
  if (entry !== undefined) places.set(entry, leaving)
  entry = readEntry()
  const revisited = entry === undefined ? undefined : places.get(entry)
  const above = climbing ? left.get(readPath()) : undefined
  climbing = false
  place = revisited ?? above ?? START
  moved = split(hash).path !== readPath()
  landings += 1
}

const readers = new Set<() => void>()
const announce = () => readers.forEach((reader) => reader())

/**
 * 先记下旧页再通知：读地址的组件一收到通知，React 就画出新页，旧页的滚动深度与焦点再也量不到。所以只挂一个监听，次序写在
 * 这里；window 上的 hashchange 不分捕获与冒泡，各挂各的，先后只看谁先登记。
 */
function onHashChange(event: HashChangeEvent) {
  land(event)
  announce()
}

function subscribe(reader: () => void) {
  if (readers.size === 0) window.addEventListener('hashchange', onHashChange)
  readers.add(reader)
  return () => {
    readers.delete(reader)
    if (readers.size === 0) window.removeEventListener('hashchange', onHashChange)
  }
}

/** 改地址，不添历史，也不算换页。replaceState 不触发 hashchange，所以自己通知。 */
function replaceHash(path: string, query = '') {
  history.replaceState(null, '', `#/${path}${query && `?${query}`}`)
  announce()
}

/**
 * 在一列里换一条：只改地址，不添历史，也不动滚动的深度。连着看了十条，按一次后退就离开（showhouse 的 02 号书
 * :ref:`左右分栏`）。去别的页仍用链接。
 */
export function replaceAddress(hash: string) {
  const { path, query } = split(hash)
  replaceHash(path, query)
}

/** 链接的 onClick：平常点照 replaceAddress 换，按住 Ctrl、Shift 点的仍归浏览器。 */
export function replaceOnClick(event: MouseEvent<HTMLAnchorElement>) {
  if (event.ctrlKey || event.metaKey || event.shiftKey) return
  event.preventDefault()
  replaceAddress(event.currentTarget.hash)
}

/** 一页的地址：离开过的，是离开时的那一个，搜索词与页码都在里面。 */
export const addressOf = (path: string) => left.get(path)?.hash ?? `#/${path}`

/**
 * 只认 hash 的路由。这一层要的是「链接能发给别人、刷新不丢」，不是嵌套路由与 loader；
 * 模式里 `$` 开头的段是参数（详情页，例如 `runs/$id`）。问号后面那一段归页面自己读写（useQueryState），它变了不算换页。
 *
 * 这里没有 `go()`：导航由 `<a href="#/slug">` 完成，浏览器自己改 hash、自己
 * 维护历史；组件只负责听懂 hashchange。多一个程序化跳转入口，就多一处可以和
 * 链接行为不一致的地方。
 */
export function useHashRoute(patterns: readonly string[], fallback: string): HashRoute {
  const path = useSyncExternalStore(subscribe, readPath)
  const landing = useLandings()
  const matched = useMemo(() => match(patterns, path), [patterns, path])

  /**
   * 认不出的地址，地址栏也改成第一页：页面在说一套、地址栏在说另一套时，复制出去就是一条会骗人的链接。
   * 用 replaceState 而不是 pushState：修正不是一次导航，不多一条历史。它改的是渲染之外的东西，所以在 effect 里调。
   */
  useEffect(() => {
    if (!matched) replaceHash(fallback)
  }, [matched, fallback])

  /** 滚的是内容列，不是窗口：壳把整页锁成一屏，对 window 调 scrollTo 是无声的空操作。新页画好了才滚得到那么深。 */
  useLayoutEffect(() => {
    if (landing === 0) return
    content()?.scrollTo({ top: place.depth })
    focusArrival()
  }, [landing])

  return useMemo(() => matched ?? { pattern: fallback, params: {} }, [matched, fallback])
}

/** 换过几次页。给要在内容列停到该停的深度以后再滚一次的地方用（page-outline.tsx）。 */
export const useLandings = () => useSyncExternalStore(subscribe, readLandings)

/** 现在是哪一页：地址里问号前面的那一段，例如 `runs/run-5d07`。 */
export const useCurrentPath = () => useSyncExternalStore(subscribe, readPath)

/**
 * 写在地址问号后面的一个状态，用法同 useState：`const [tab, setTab] = useQueryState('tab')`。没有写是 null，写 null 是去掉。
 * 离开再回来、刷新、把链接发出去，都还在；哪些状态该放这里，见 showhouse 的 02 号书 :ref:`状态归属`。
 */
export function useQueryState(name: string) {
  const query = useSyncExternalStore(subscribe, readQuery)
  const set = useCallback(
    (value: string | null) => {
      // 从地址现读，不用这次渲染时的：同一个事件里接连改两个，后一个不会盖掉前一个。
      const next = new URLSearchParams(readQuery())
      if (value === null) next.delete(name)
      else next.set(name, value)
      replaceHash(readPath(), next.toString())
    },
    [name],
  )
  return [new URLSearchParams(query).get(name), set] as const
}
