import { motion } from 'motion/react'
import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from 'react'
import { usePanelCallbackRef, type GroupProps } from 'react-resizable-panels'

import { cn } from 'cn'
import { ChevronLeft, ChevronRight } from 'lucide-react'

import { buttonVariants } from '@/components/ui/button'
import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from '@/components/ui/resizable'
import { splitKey } from '@/settings/storage-key'

import { NavIndicator } from './nav-indicator'
import { replaceAddress, replaceOnClick, useCurrentPath } from './use-hash-route'

/**
 * 左右分栏（showhouse 的 02 号书 :ref:`左右分栏`）：列表与详情用 SplitPage，它代替 PageBody；两样对着看用 Compare。
 * 尺寸都以 rem 计，字号变大，放不放得下的门槛跟着变。
 */
const LIST_MIN = 14
const LIST_START = 18
const LIST_MAX = 28
/** 列表旁边至少留给详情的宽。 */
const DETAIL_MIN = 26
/** 对着看的两栏各自至少多宽。 */
const SIDE_MIN = 18
/** 两条分隔各占多宽：下面的 w-2 与 w-4。 */
const LIST_HANDLE = 0.5
const SIDE_HANDLE = 1

const rem = () => Number.parseFloat(getComputedStyle(document.documentElement).fontSize)

/** 放不放得下两栏与中间的分隔（needed，rem），看这一块自己有多宽：视口不知道侧栏占了多少。第一帧画出来以前就量好。 */
function useRoom<T extends HTMLElement>(needed: number) {
  const ref = useRef<T>(null)
  const [fits, setFits] = useState(false)
  useLayoutEffect(() => {
    const node = ref.current!
    const measure = () => setFits(node.clientWidth >= needed * rem())
    measure()
    const watch = new ResizeObserver(measure)
    watch.observe(node)
    return () => watch.disconnect()
  }, [needed])
  return { ref, fits }
}

function readSize(name: string): string | null {
  try {
    return localStorage.getItem(splitKey(name))
  } catch {
    return null
  }
}

function writeSize(name: string, size: string | null) {
  try {
    if (size === null) localStorage.removeItem(splitKey(name))
    else localStorage.setItem(splitKey(name), size)
  } catch {
    // 隐私模式下会抛；活在这一屏里也够用，与 shell-prefs.ts 同一取舍。
  }
}

/**
 * 第一栏的尺寸：人拖过、按方向键调过的，照分栏的名字存下；此后这一块每变一次宽窄，都照存下的重新摆。不用库的
 * useDefaultLayout：它存的是占几成，窗口变窄时被最小宽度挤过的那一次，库当成原来的，窗口再宽也回不去
 * （showhouse 的 02 号书 :ref:`侧栏的几何`）。
 */
function useFirstSize({
  id,
  name,
  start,
  unit,
}: {
  /** 第一栏的 id。 */
  id: string
  name: string
  start: string
  /** 列表只要放得下名字，存像素；对着看的两栏随窗口一起变宽，存占几成。 */
  unit: 'px' | '%'
}) {
  // 状态，不是 ref：装上以后分栏组要再渲染一次才登记它，登记以前摆不了。
  const [panel, panelRef] = usePanelCallbackRef()
  const group = useRef<HTMLDivElement>(null)
  const size = useRef<string | null>(null)
  if (size.current === null) size.current = readSize(name) ?? start

  useLayoutEffect(() => {
    if (!panel) return
    const arrange = () => panel.resize(size.current!)
    arrange()
    const follow = new ResizeObserver(arrange)
    follow.observe(group.current!)
    return () => follow.disconnect()
  }, [panel])

  const onLayoutChanged = useCallback<NonNullable<GroupProps['onLayoutChanged']>>(
    (layout, meta) => {
      const share = layout[id]
      if (!meta.isUserInteraction || share === undefined) return
      // 按键的那一刻页面还没有重新画，量到的是按之前的像素，所以从新的布局换算。
      const panels = [...group.current!.children].filter((node) => node.matches('[data-panel]'))
      const width = panels.reduce((sum, node) => sum + node.getBoundingClientRect().width, 0)
      size.current = unit === '%' ? `${share}%` : `${Math.round((share / 100) * width)}px`
      writeSize(name, size.current)
    },
    [id, name, unit],
  )

  const reset = useCallback(() => {
    size.current = start
    writeSize(name, null)
    panel?.resize(start)
  }, [name, panel, start])

  return { group, panelRef, onLayoutChanged, reset }
}

/**
 * 两栏与中间那条分隔。放得下时各占一屏里的一列；放不下时是同一棵树摊平成普通的上下排（index.css 的
 * split-group），第二栏在两种样子之间不重新挂载。first 不给时只有第二栏。
 */
function Split({
  fits,
  flat = !fits,
  first,
  second,
  size,
  bounds,
  handle,
}: {
  fits: boolean
  /** 放不下时摊平，缺省是；只剩第二栏、又要锁在一屏里的不摊平。 */
  flat?: boolean
  first: ReactNode
  second: ReactNode
  size: Omit<Parameters<typeof useFirstSize>[0], 'id'>
  bounds: { min: string; max?: string; rest: string }
  handle: { label: string; className: string; grip?: boolean }
}) {
  // 库把它写成 DOM 的 id，分隔条靠它说自己管的是哪一栏；两处分栏套着用，所以带上各自的名字。
  const id = `split-${size.name}`
  const { group, panelRef, onLayoutChanged, reset } = useFirstSize({ id, ...size })
  const handleRef = useRef<HTMLDivElement>(null)
  return (
    <ResizablePanelGroup
      elementRef={group}
      orientation="horizontal"
      data-slot="split-group"
      data-flat={flat ? '' : undefined}
      disabled={!fits}
      onLayoutChanged={onLayoutChanged}
    >
      {first && (
        <ResizablePanel
          id={id}
          panelRef={panelRef}
          defaultSize={size.start}
          minSize={fits ? bounds.min : undefined}
          maxSize={fits ? bounds.max : undefined}
          // 库报的是占几成，读屏软件念出来是一个没有单位的数；补上像素，同侧栏那一条。
          onResize={({ inPixels }) =>
            handleRef.current?.setAttribute('aria-valuetext', `${Math.round(inPixels)} 像素`)
          }
        >
          {first}
        </ResizablePanel>
      )}
      {first && (
        <ResizableHandle
          elementRef={handleRef}
          data-slot="split-handle"
          aria-label={handle.label}
          withHandle={handle.grip}
          disableDoubleClick
          onDoubleClick={reset}
          className={handle.className}
        />
      )}
      <ResizablePanel id={`${id}-rest`} minSize={fits ? bounds.rest : undefined}>
        {second}
      </ResizablePanel>
    </ResizablePanelGroup>
  )
}

/**
 * 右边那一栏。外面这一层在换一条时留着，前一条与后一条画在这里，焦点与位置都不变；里面那一块按这一条作 key，从头画起
 * （showhouse 的 02 号书 :ref:`放不下列表时`）。
 */
function CurrentItem({
  className,
  locked,
  pager,
  children,
}: {
  className: string
  locked: boolean
  pager: ReactNode
  children: ReactNode
}) {
  const path = useCurrentPath()
  const shown = useRef(path)
  // 锁在一屏里时，右边那一块自己滚，换一条跟着重画，本来就在开头；整页滚的，滚的是内容列，它不重画。
  useLayoutEffect(() => {
    if (shown.current === path) return
    shown.current = path
    if (!locked) document.getElementById('content')?.scrollTo({ top: 0 })
  }, [path, locked])
  return (
    <div className={cn('flex flex-col', locked && 'h-full')}>
      {pager && <div className="shrink-0 px-4 pt-6 md:px-8">{pager}</div>}
      <div
        key={path}
        data-slot="split-pane"
        className={cn(locked && 'min-h-0 flex-1 overflow-y-auto', className, pager && 'pt-5')}
      >
        {children}
      </div>
    </div>
  )
}

/**
 * 一条接一条看的详情页：左边同一级的列表，右边这一条。代替 PageBody，占满页头到状态栏之间；meta.ts 里写
 * `split: true` 与 `maxWidth: '100%'`。放不下时只画右边，照普通的一页整页滚；给了 pinned 时仍锁在一屏里。
 *
 * 最外层带着 `data-split`（both 或 one）与 `group/split`，两种样子要写得不同时用它。
 */
export function SplitPage({
  name,
  list,
  pager,
  pinned = false,
  children,
}: {
  /** 这一处分栏的名字，列表的宽度照它存。 */
  name: string
  /** SplitList，或者它还没到时的骨架。 */
  list: ReactNode
  /** SplitPager，或者它还没到时一样高的骨架：放不下列表时代替列表。 */
  pager?: ReactNode
  /**
   * 右边底下有一直要在眼前的东西，例如写一行的输入框：只剩右边时也锁在一屏里。两种样子里，右边那一块都写 `h-full`，
   * 长的在自己里面滚。
   */
  pinned?: boolean
  children: ReactNode
}) {
  const { ref, fits } = useRoom<HTMLElement>(LIST_MIN + LIST_HANDLE + DETAIL_MIN)
  const locked = fits || pinned
  return (
    <article
      ref={ref}
      data-slot="split-page"
      data-split={fits ? 'both' : 'one'}
      // 3.5rem 是页头（page-chrome.tsx 的 h-14）。窗口矮过 24rem 时两栏挤得没法看，改由整页滚。
      className={cn('group/split measure-text', locked && 'h-[calc(100%-3.5rem)] min-h-96')}
    >
      <Split
        fits={fits}
        flat={!locked}
        size={{ name, start: `${LIST_START}rem`, unit: 'px' }}
        bounds={{ min: `${LIST_MIN}rem`, max: `${LIST_MAX}rem`, rest: `${DETAIL_MIN}rem` }}
        handle={{
          label: '调整列表宽度',
          className:
            'w-2 bg-transparent after:w-px after:bg-border after:transition-colors hover:after:bg-ring data-[separator=active]:after:bg-ring',
        }}
        first={
          fits && (
            // layoutScroll：指示条从一行滑到另一行时，Motion 把这一栏滚过的距离算进去。
            <motion.div
              layoutScroll
              data-slot="split-pane"
              // 行的字与页头的标题落在同一条左边线上：这里 1.25rem，行自己 0.75rem。
              className="h-full overflow-y-auto py-3 pr-1 pl-5"
            >
              {list}
            </motion.div>
          )
        }
        second={
          <CurrentItem
            className={fits ? 'px-6 py-5' : 'px-4 py-8 md:px-8'}
            locked={locked}
            pager={!fits && pager}
          >
            {children}
          </CurrentItem>
        }
      />
    </article>
  )
}

/** 列表的一行：编号、它的地址，与这一行里画什么。 */
export type SplitRow = { id: string; href: string; content: ReactNode }

/**
 * 分栏左边的列表。每一行是链接，按住 Ctrl 点照浏览器的打开新标签页；平常点与上下方向键换右边那一条，只改地址，不添历史。
 * 整个列表在 Tab 的次序里只占一站：几百行时，Tab 一下就到右边。
 */
export function SplitList({
  label,
  rows,
  current,
}: {
  label: string
  rows: readonly SplitRow[]
  current: string
}) {
  const list = useRef<HTMLUListElement>(null)
  useEffect(() => {
    list.current?.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest' })
  }, [current])

  const onKeyDown = (event: KeyboardEvent<HTMLAnchorElement>) => {
    const by = { ArrowUp: -1, ArrowDown: 1 }[event.key]
    if (by === undefined || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return
    event.preventDefault()
    const links = [...list.current!.querySelectorAll('a')]
    const next = links[links.indexOf(event.currentTarget) + by]
    if (!next) return
    next.focus()
    replaceAddress(next.hash)
  }

  const entry = rows.some(({ id }) => id === current) ? current : rows[0]?.id
  return (
    <nav aria-label={label}>
      <ul ref={list} className="space-y-0.5">
        {rows.map(({ id, href, content }) => (
          <li key={id} className="relative">
            <a
              href={href}
              tabIndex={id === entry ? 0 : -1}
              aria-current={id === current ? 'page' : undefined}
              onClick={replaceOnClick}
              onKeyDown={onKeyDown}
              className="hover:bg-press aria-[current]:bg-card aria-[current]:shadow-raise block rounded-md px-3 py-2 text-sm transition-colors"
            >
              {content}
            </a>
            {id === current && <NavIndicator id={`split-${label}`} />}
          </li>
        ))}
      </ul>
    </nav>
  )
}

/** 停用的那一个仍收得到焦点，按下去什么也不做。 */
const stay = (event: MouseEvent) => event.preventDefault()

/**
 * 放不下列表时代替它的前一条与后一条，交给 SplitPage 的 pager。认的是 SplitList 的同一份 rows 与 current，换一条的规矩也
 * 相同：只改地址，不添历史。current 不在 rows 里时不画。
 *
 * 到了头的那一个停用，不换成别的元素：它指着正在看的这一条，焦点与位置都还在（showhouse 的 02 号书 :ref:`放不下列表时`）。
 */
export function SplitPager({
  label,
  rows,
  current,
  previous,
  next,
}: {
  label: string
  rows: readonly Pick<SplitRow, 'id' | 'href'>[]
  current: string
  /** 两个按钮上的字，例如“前一步”。 */
  previous: string
  next: string
}) {
  const at = rows.findIndex(({ id }) => id === current)
  if (at < 0) return null
  const go = (to: number) => ({
    href: (rows[to] ?? rows[at]).href,
    'aria-disabled': rows[to] === undefined,
    onClick: rows[to] ? replaceOnClick : stay,
    // 去的是另一条地址，所以是链接；Base UI 的 Button 换上 <a>，读屏软件念成按钮。
    'data-variant': 'outline',
    'data-size': 'sm',
    className: cn(buttonVariants({ variant: 'outline', size: 'sm' })),
  })
  return (
    <nav aria-label={label} className="flex gap-2">
      <a {...go(at - 1)}>
        <ChevronLeft data-icon="inline-start" />
        {previous}
      </a>
      <a {...go(at + 1)}>
        {next}
        <ChevronRight data-icon="inline-end" />
      </a>
    </nav>
  )
}

/**
 * 同一条记录的两样东西对着看，两边从同一条线开始。放得下时左右排，各占满这一块的高度，长的在自己里面滚：放进来的那一块
 * 自己写 `h-full` 与里面哪里滚。放不下时上下排，各照内容的高度。最外层带着 `data-compare`（beside 或 stacked）与
 * `group/compare`，两种样子要写得不同时用它。
 */
export function Compare({
  name,
  start = '50%',
  first,
  second,
}: {
  /** 这一处的名字，两边怎样分照它存。 */
  name: string
  /** 没有拖过时第一边占几成；两边一样要紧的不写。 */
  start?: `${number}%`
  first: ReactNode
  second: ReactNode
}) {
  const { ref, fits } = useRoom<HTMLDivElement>(SIDE_MIN + SIDE_HANDLE + SIDE_MIN)
  return (
    <div
      ref={ref}
      data-slot="compare"
      data-compare={fits ? 'beside' : 'stacked'}
      className={cn('group/compare', fits ? 'min-h-64 flex-1' : 'shrink-0')}
    >
      <Split
        fits={fits}
        size={{ name, start, unit: '%' }}
        bounds={{ min: `${SIDE_MIN}rem`, rest: `${SIDE_MIN}rem` }}
        handle={{
          label: '调整两边的宽度',
          grip: true,
          className:
            'w-4 bg-transparent after:hidden [&>div]:transition-colors hover:[&>div]:bg-ring data-[separator=active]:[&>div]:bg-ring',
        }}
        first={first}
        second={second}
      />
    </div>
  )
}
