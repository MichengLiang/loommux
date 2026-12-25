import { defaultRangeExtractor, useVirtualizer } from '@tanstack/react-virtual'
import { ArrowDown } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from 'react'

import { cn } from 'cn'

import { Button } from '@/components/ui/button'

/** 没有折行的一行多高（text-sm 配 leading-relaxed）。只是画出来以前的估计，画出来的照实量。 */
const LINE_HEIGHT = 22.75

type Span = { first: number; last: number }

/**
 * 选中的是哪几行。看不见的行会从页面上拿掉，选区的一头跟着没了，跨几屏的选取就断了、复制不全；所以选中的几行一直画着。
 * dragging 是正按着鼠标选。
 */
function useSelectedLines(scrollRef: RefObject<HTMLElement | null>) {
  const [selected, setSelected] = useState<Span | null>(null)
  const [pressed, setPressed] = useState(false)
  useEffect(() => {
    const listening = new AbortController()
    const { signal } = listening
    document.addEventListener(
      'selectionchange',
      () => {
        const selection = document.getSelection()
        const rows =
          selection && !selection.isCollapsed
            ? [...scrollRef.current!.querySelectorAll<HTMLElement>('[data-index]')].filter((row) =>
                selection.containsNode(row, true),
              )
            : []
        const first = Number(rows[0]?.dataset.index)
        const last = Number(rows.at(-1)?.dataset.index)
        setSelected((was) => {
          if (rows.length === 0) return null
          return was?.first === first && was.last === last ? was : { first, last }
        })
      },
      { signal },
    )
    scrollRef.current!.addEventListener('pointerdown', () => setPressed(true), { signal })
    for (const end of ['pointerup', 'pointercancel'])
      window.addEventListener(end, () => setPressed(false), { signal })
    return () => listening.abort()
  }, [scrollRef])
  return { selected, dragging: pressed && selected !== null }
}

/** 只画看得见的几行；从末尾读起的，停在底部时跟着新内容走。 */
function useTail(
  scrollRef: RefObject<HTMLElement | null>,
  { count, from }: { count: number; from: 'start' | 'end' },
) {
  const { selected, dragging } = useSelectedLines(scrollRef)
  // oxlint-disable-next-line react/incompatible-library -- 它交回的总是同一个对象，里面的内容在变；这里没有开 React 编译器，不会拿旧的来画。
  const virtualizer = useVirtualizer({
    count,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => LINE_HEIGHT,
    // 库自己量的取整，一行差四分之一像素，几十行就离底十来个像素。
    measureElement: (row) => row.getBoundingClientRect().height,
    overscan: 20,
    paddingStart: 8,
    paddingEnd: 8,
    anchorTo: from,
    // 正按着鼠标选的时候不跟：字从指针底下跑掉，选中的就不是想选的。
    followOnAppend: !dragging,
    rangeExtractor: (range) => {
      const drawn = new Set(defaultRangeExtractor(range))
      if (selected)
        for (let i = selected.first; i <= selected.last && i < count; i += 1) drawn.add(i)
      return [...drawn].sort((a, b) => a - b)
    },
  })
  const tailing = from === 'end'
  useLayoutEffect(() => {
    if (tailing) virtualizer.scrollToEnd()
  }, [tailing, virtualizer])
  // 库只管内容变长变短。框自己变矮（窗口拉矮、底下多出一栏原因）也要贴回底部，不然遮住的正是最后几行：离底的距离不比
  // 变矮的那一截多，变之前就在底部。
  useEffect(() => {
    if (!tailing) return
    const node = scrollRef.current!
    let height = node.clientHeight
    const watch = new ResizeObserver(() => {
      const shrunk = Math.max(0, height - node.clientHeight)
      height = node.clientHeight
      if (virtualizer.isAtEnd(shrunk + 1)) virtualizer.scrollToEnd()
    })
    watch.observe(node)
    return () => watch.disconnect()
  }, [scrollRef, tailing, virtualizer])
  return virtualizer
}

/**
 * 浏览器按这几个键是一路滚过去；路上每量准一行，virtualizer 都要改一次滚动位置，那一趟就断在半路，翻不足一屏、到不了头。所以
 * 换成一步到位。交回这个键归不归它管。
 */
function scrollByKey(virtualizer: ReturnType<typeof useTail>, key: string, height: number) {
  // 上一屏的末尾留一点在眼前，接得上；八分之七是浏览器自己的翻法。
  const page = (height * 7) / 8
  if (key === 'Home') virtualizer.scrollToOffset(0)
  else if (key === 'End') virtualizer.scrollToEnd()
  else if (key === 'PageUp') virtualizer.scrollBy(-page)
  else if (key === 'PageDown') virtualizer.scrollBy(page)
  else return false
  return true
}

/**
 * 不断增长的输出在里面滚的那一块（showhouse 的 02 号书 :ref:`不断增长的输出`）：只画看得见的几十行，多长都一样快；停在底部时
 * 跟着新内容走，往上翻了就停住；离开底部时，右下角浮出“回到底部”。
 *
 * 高度由 className 给：在分栏里占满那一栏，单独放时写一个最大高度。
 */
export function LogView({
  label,
  count,
  text,
  from = 'end',
  className,
  children,
}: {
  /** 这一块的名字，读屏软件念它。 */
  label: string
  /** 一共多少行。 */
  count: number
  /** 全文，不带颜色；全选再复制时用。 */
  text: () => string
  /** 从哪一头读起。end：打开就在最新一行，接着跟，给还在长的。start：从第一行读起，不跟，也没有“回到底部”，给写完了的。 */
  from?: 'start' | 'end'
  className?: string
  /** 第几行画成什么样，从 0 数起。空行画一个换行：什么都不画的一行，复制时会丢。 */
  children: (index: number) => ReactNode
}) {
  const scrollRef = useRef<HTMLElement>(null)
  const virtualizer = useTail(scrollRef, { count, from })

  return (
    <div className={cn('relative flex min-h-0 flex-col', className)}>
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- 滚得动的一块，浏览器本来就认这几个键，这里只换走法。 */}
      <section
        ref={scrollRef}
        data-slot="log"
        aria-label={label}
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 里面多半没有可聚焦的东西，不聚焦这一块，只用键盘的人滚不动它。
        tabIndex={0}
        onKeyDown={(event) => {
          const { currentTarget: node, key, ctrlKey, metaKey } = event
          if (event.target !== node || event.shiftKey || event.altKey) return
          // 只选这一块，不选整页。选的是装着各行的那一层，以后滚到的行也算选中。
          if (key === 'a' && (ctrlKey || metaKey)) document.getSelection()!.selectAllChildren(node)
          else if (!scrollByKey(virtualizer, key, node.clientHeight)) return
          event.preventDefault()
        }}
        // 整块都选中了，复制的就是全文，不是画着的那几十行。拖着选的，两头落在字上；落在这一块本身的只有全选。
        onCopy={(event) => {
          const { anchorNode, focusNode } = document.getSelection()!
          if (anchorNode !== event.currentTarget || focusNode !== event.currentTarget) return
          event.clipboardData.setData('text/plain', text())
          event.preventDefault()
        }}
        // 眼前的行由 virtualizer 留在原处，浏览器再挪一次就挪过了头。
        className="min-h-0 overflow-y-auto [overflow-anchor:none]"
      >
        <div
          className="flow-root font-mono text-sm leading-relaxed wrap-anywhere whitespace-pre-wrap"
          style={{ height: virtualizer.getTotalSize() }}
        >
          {virtualizer.getVirtualItems().map(({ key, index, start }, i, rows) => (
            <div
              key={key}
              ref={virtualizer.measureElement}
              data-index={index}
              className="min-h-[1lh] px-3"
              // 没画的那几行用外边距空出来。不用绝对定位：那样复制出来的几行之间没有换行。
              style={{ marginTop: start - (rows[i - 1]?.end ?? 0) }}
            >
              {children(index)}
            </div>
          ))}
        </div>
      </section>
      {from === 'end' && !virtualizer.isAtEnd() && (
        // 盖在内容上，不占行：出现与消失都不挪动正文。
        <Button
          variant="outline"
          size="sm"
          className="bg-card absolute right-4 bottom-3 shadow-sm"
          onClick={() => {
            virtualizer.scrollToEnd()
            // 按钮这就不在了，焦点交给它管的那一块。
            scrollRef.current?.focus()
          }}
        >
          <ArrowDown data-icon="inline-start" />
          回到底部
        </Button>
      )}
    </div>
  )
}
