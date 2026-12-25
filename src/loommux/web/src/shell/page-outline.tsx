import { useEffect, useRef, useState, type MouseEvent } from 'react'

import type { LucideIcon } from 'lucide-react'

import { NavIndicator } from './nav-indicator'
import { useCurrentPath, useLandings, useQueryState } from './use-hash-route'

/** 一页里的一组：id 同时是那一组容器的 id 与地址里 `?section=` 的值。 */
export type OutlineItem = { id: string; title: string; icon?: LucideIcon }

/** 滚动的是内容列（app-shell.tsx）。 */
const content = () => document.getElementById('content')!

/**
 * 滚到了哪一组：组名到了读线以上，就算读到它。读线平时在组停下来的地方（scroll-margin）；剩下的路不够一屏时，它随着
 * 往下滚移到可视区的底边，后面几组滚不到顶，也都轮得到（showhouse 的 02 号书 :ref:`页内大纲`）。
 */
function readingAt(items: readonly OutlineItem[]) {
  const sections = items.flatMap(({ id }) => document.getElementById(id) ?? [])
  if (sections.length === 0) return items[0]?.id
  const { scrollTop, scrollHeight, clientHeight } = content()
  const rest = Number.parseFloat(getComputedStyle(sections[0]).scrollMarginTop)
  const most = scrollHeight - clientHeight
  const tail = Math.min(most, clientHeight - rest)
  const into = tail > 0 ? Math.max(0, 1 - (most - scrollTop) / tail) : 0
  // 多 1px：停下来的位置会差零点几像素。
  const line = content().getBoundingClientRect().top + rest + into * (clientHeight - rest) + 1
  return (
    sections.findLast((section) => section.getBoundingClientRect().top <= line) ?? sections[0]
  ).id
}

/** 滚到那一组，焦点也过去：接着按 Tab，进的是它的第一个控件。落点不画焦点环（index.css）。 */
function arrive(section: HTMLElement) {
  section.tabIndex = -1
  section.scrollIntoView()
  section.focus({ preventScroll: true })
}

/**
 * 此刻在哪一组。地址里写着 `?section=` 时以它为准，点大纲、从别处链过来写的都是它；人真的滚动了，就从地址里去掉，改由
 * 滚动的位置说。放手看的是位置变了没有，不看按了什么：点侧栏离开之前就去掉的话，后退回不到这一组。
 */
function useSections(items: readonly OutlineItem[]) {
  const [asked, setAsked] = useQueryState('section')
  const [read, setRead] = useState(items[0]?.id)
  const landing = useLandings()
  const held = items.some(({ id }) => id === asked) ? asked : null
  /** 对准以后停在哪里，那时内容有多高；没有以地址为准时是 null。 */
  const aligned = useRef<Pick<Element, 'scrollTop' | 'scrollHeight'> | null>(null)

  // 换页时内容列先滚到该停的深度（use-hash-route.ts），所以每换一次，重新过去一次。
  useEffect(() => {
    const section = held === null ? null : document.getElementById(held)
    const article = section?.closest('article')
    if (!section || !article) return
    arrive(section)
    // 上面几组的数据晚到、窗口变高变矮，都会把它挪开：再对准，不算人滚的。
    const mark = () => {
      const { scrollTop, scrollHeight } = content()
      aligned.current = { scrollTop, scrollHeight }
    }
    const keep = new ResizeObserver(() => {
      section.scrollIntoView()
      mark()
    })
    keep.observe(article)
    keep.observe(content())
    mark()
    return () => {
      keep.disconnect()
      aligned.current = null
    }
  }, [held, landing])

  useEffect(() => {
    const onScroll = () => {
      if (aligned.current) {
        const { scrollTop, scrollHeight } = content()
        // 内容高了矮了，浏览器自己也会挪一下（滚动锚定），这不是人滚的，留给上面重新对准。
        if (scrollHeight !== aligned.current.scrollHeight) return
        if (Math.abs(scrollTop - aligned.current.scrollTop) <= 1) return
        setAsked(null)
      }
      setRead(readingAt(items))
    }
    const scroller = content()
    scroller.addEventListener('scroll', onScroll, { passive: true })
    return () => scroller.removeEventListener('scroll', onScroll)
  }, [items, setAsked])

  const go = (id: string) => {
    if (id === held) arrive(document.getElementById(id)!)
    else setAsked(id)
  }
  return { current: held ?? read, go }
}

/** 页内大纲（showhouse 的 02 号书 :ref:`页内大纲`）。按住 Ctrl、Shift 或用中键点，照浏览器的在新标签页、新窗口打开。 */
export function PageOutline({
  items,
  className,
}: {
  items: readonly OutlineItem[]
  className?: string
}) {
  const path = useCurrentPath()
  const { current, go } = useSections(items)

  const onClick = (event: MouseEvent, id: string) => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return
    event.preventDefault()
    go(id)
  }

  return (
    <nav aria-label="本页" data-slot="page-outline" className={className}>
      <ul className="space-y-0.5">
        {items.map(({ id, title, icon: Icon }) => (
          <li key={id} className="relative">
            <a
              href={`#/${path}?section=${encodeURIComponent(id)}`}
              aria-current={current === id ? 'location' : undefined}
              onClick={(event) => onClick(event, id)}
              className="text-muted-foreground hover:bg-press hover:text-foreground aria-[current]:bg-card aria-[current]:shadow-raise aria-[current]:text-foreground flex items-center gap-2 rounded-md px-3 py-1.5 text-sm transition-colors"
            >
              {Icon && <Icon aria-hidden="true" className="size-4 shrink-0" />}
              <span className="truncate">{title}</span>
            </a>
            {current === id && <NavIndicator id="outline-indicator" />}
          </li>
        ))}
      </ul>
    </nav>
  )
}
