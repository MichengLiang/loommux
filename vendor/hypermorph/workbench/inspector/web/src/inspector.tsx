/**
 * 检查器：宿主里此刻开着哪些对象，打开哪个就看哪个（Smalltalk 的 Inspector：任何活对象都可以
 * 拿起来看、按它的按钮）。面板照温室的照料台：挂载就持有自己的对象，折叠或标签页在后台时
 * 暂停，关闭就释放；整页仍是一条观察流。属性与按钮全部由描述生成，检查器不认识任何领域。
 *
 * 目录在壳的侧栏里（directory.tsx），正文全给面板（docs/explanation/matching/inspector.rst 的“面板”）：
 * 可以同时开几块，按列排、各自往下长。一块面板打开时分到当时最矮的一列，之后不再挪：折叠、关闭别的面板，
 * 它都留在原地——人正在读的那一块不因为旁边的动作跳走。列数由容器宽度与阅读的行宽定；只有列数变了（窗口
 * 变宽变窄，那是对整页的动作）才把面板重新排一遍，回到一个排过的列数时照那时的排法。打开了哪几块、各在哪一列，
 * 写在地址里（route.ts）。
 *
 * 列是面板自己的位置，不是它的父节点：所有面板是同一个网格的直接子元素，换列只改 grid-column。React 的组件跟着
 * 它在树里的位置，换了父节点就卸载重建——折叠、写到一半的参数、焦点、面板里的滚动与对象的持有一起丢掉。
 */
import { sameLife } from '@hypermorph/state'
import { ChevronRight, X } from 'lucide-react'
import {
  type CSSProperties,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from 'react'
import { LiveObjectView } from '@/components/live/live-object-view'
import { type Live, type ObjectLife, useLive } from '@/components/live/use-live'
import { useDirectory } from '@/components/live/watching'
import { Button } from '@/components/ui/button'
import { Card, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { type Opened, setOpen } from '@/route'
import { cn } from 'cn'

// 一列的最窄宽度是阅读的行宽（壳的设置页可调）：长值占满面板的整行，面板要读得下一行字。放不下两列就是一列；
// 行宽拉到不限时变量是 100%，这一列就是整个网格，面板一列铺满。
const TRACKS = 'repeat(auto-fill, minmax(min(100%, var(--app-measure)), 1fr))'

// 面板按打开的先后排在这一个网格里（键盘的次序因此是打开的先后，与地址相同，不随窗口宽度变），列是每块面板自己的
// grid-column。一列里各自往下长靠行：行高 1px、行间距为零，每块面板跨“自己的高度加上间距”那么多行（useRowSpan），
// dense 让它落在这一列里最上面的空处，同一列的面板因此按打开的先后叠起来。最后一块的跨度里多算了一个间距，网格底部
// 用负的外边距抵掉，版面与各列各自堆叠时相同。
const PANELS: CSSProperties = {
  gridTemplateColumns: TRACKS,
  gridAutoRows: '1px',
  gridAutoFlow: 'row dense',
  rowGap: 0,
  columnGap: 'var(--panel-gap)',
  alignItems: 'start',
  marginBlockEnd: 'calc(-1 * var(--panel-gap))',
}

// 列数由 CSS 定，从一把不放东西的尺读：列数刚变少时，面板网格里还放在超出列数那一列的面板会长出隐式的列，
// 它的 grid-template-columns 读出来连隐式的列也算上（实测 auto-fill 一列时读出 "576px 8px"），列数就降不下来。
const RULER: CSSProperties = {
  gridTemplateColumns: TRACKS,
  columnGap: 'var(--panel-gap)',
  height: 0,
  visibility: 'hidden',
}

/**
 * 面板量自己的高度，写成跨几行（高度加上与下一块之间的间距）。直接写在样式上，不经 React state：ResizeObserver
 * 在布局之后、绘制之前送达，这里写下的跨度在同一帧生效；经过 state 就要等下一次渲染，中间画出一帧重叠的面板。
 */
function useRowSpan() {
  const ref = useRef<HTMLElement>(null)
  useLayoutEffect(() => {
    const element = ref.current
    if (element === null) return
    // 面板总是面板网格的直接子元素；间距从网格读，与列之间的间距是同一个值。
    const grid = element.parentElement as HTMLElement
    const apply = (height: number) => {
      const gap = Number.parseFloat(getComputedStyle(grid).columnGap) || 0
      element.style.gridRowEnd = `span ${Math.max(1, Math.ceil(height + gap))}`
    }
    apply(element.getBoundingClientRect().height)
    const observer = new ResizeObserver(([entry]) => apply(entry.borderBoxSize[0].blockSize))
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return ref
}

/** 面板头：它是谁（身份、类名、类说明）与此刻的版本——版本让“刚才那条命令提交的是第几版”与页面对得上。 */
function PanelHead({
  id,
  live,
  collapsed,
  onCollapse,
  onClose,
}: {
  id: string
  live: Live
  collapsed: boolean
  onCollapse: () => void
  onClose: () => void
}) {
  const view = live.view
  return (
    <span className="grid gap-0.5">
      <span className="-ml-2 flex min-w-0 items-center gap-1">
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={collapsed ? '展开' : '折叠'}
          aria-expanded={!collapsed}
          onClick={onCollapse}
        >
          <ChevronRight className={cn('transition-transform', !collapsed && 'rotate-90')} />
        </Button>
        <span className="min-w-0 truncate">{id}</span>
        {view !== null && (
          <span data-class className="shrink-0 text-xs font-normal text-muted-foreground">
            {view.name}
          </span>
        )}
        {live.version !== null && (
          <span
            data-version-label
            className="ml-auto shrink-0 text-xs font-normal text-muted-foreground tabular-nums"
          >
            v{live.version}
          </span>
        )}
        <Button
          variant="ghost"
          size="icon-sm"
          data-variant="ghost"
          data-size="icon-sm"
          aria-label={`关闭${id}`}
          className={live.version === null ? 'ml-auto' : undefined}
          onClick={onClose}
        >
          <X />
        </Button>
      </span>
      {view !== null && <About view={view} collapsed={collapsed} />}
    </span>
  )
}

/**
 * 面板头里的类说明：摘要行，展开时再写正文——这个对象是什么、规矩是什么、几样命令怎样配合着用。两样都是描述切好的
 * 原文（design-direction 的“说明有结构：切一次，原样交出”），正文的折行照源码。
 */
function About({ view, collapsed }: { view: NonNullable<Live['view']>; collapsed: boolean }) {
  return (
    <>
      {view.description && (
        <span className="text-sm font-normal text-muted-foreground">{view.description}</span>
      )}
      {!collapsed && view.explanation && (
        <span
          data-explanation
          className="text-sm font-normal whitespace-pre-line text-muted-foreground"
        >
          {view.explanation}
        </span>
      )}
    </>
  )
}

function Panel({
  id,
  column,
  onClose,
  onEnded,
}: {
  id: string
  column: number
  onClose: () => void
  onEnded: (life: ObjectLife | null) => void
}) {
  const span = useRowSpan()
  const [collapsed, setCollapsed] = useState(false)
  const live = useLive(id, { paused: collapsed })
  // 一块面板看一个对象：它接上的第一生。之后条目换成了另一生（断线期间同一身份关了又开），这块面板看的那一个
  // 就已经不在了，与收到 closed 同样处理。
  const [own, setOwn] = useState<ObjectLife | null>(live.life)
  if (own === null && live.life !== null) setOwn(live.life)
  const ended = live.status === 'closed' || (live.life !== null && !sameLife(own, live.life))
  // 只在结束转换时报告，但交给最新的回调；父组件重画不应重复报告同一生的结束。
  const reportEnded = useEffectEvent(() => onEnded(own))
  useEffect(() => {
    if (ended) reportEnded()
  }, [ended])
  const header = (
    <PanelHead
      id={id}
      live={live}
      collapsed={collapsed}
      onCollapse={() => setCollapsed(!collapsed)}
      onClose={onClose}
    />
  )
  return (
    <section
      ref={span}
      aria-label={id}
      data-panel={id}
      data-column={column}
      style={{ gridColumn: column + 1 }}
      // 列里的一格能窄过面板内容的最小宽度：面板里只要有一处不折行的东西（例如摘要行很长的命令按钮），隐式的 auto 列就按它长，
      // 整列伸出页面（实测 hora 的桌面：390 宽整页宽到 524）。按钮在面板里截断，宽表格由它自己的滚动区接住。
      className="min-w-0"
      data-status={live.status}
      data-version={live.version ?? ''}
    >
      {collapsed && (
        <Card>
          <CardHeader>
            <CardTitle>{header}</CardTitle>
            <CardDescription>已折叠，暂停更新</CardDescription>
          </CardHeader>
        </Card>
      )}
      {/*
        折叠只是收起：正文仍挂着、藏起来，写到一半的参数、回执与面板里的滚动展开时都在——卸载了就找不回来。观察由上面的
        paused 暂停，不释放；React 的 <Activity mode="hidden"> 会在藏起时清理 effect、释放持有，所以不用它。
      */}
      <div hidden={collapsed}>
        <LiveObjectView live={live} title={header} provenance />
      </div>
    </section>
  )
}

/**
 * 把还没有列（新打开的、地址里没写列的）或列超出了此刻列数的面板分到列里：每一块去当时最矮的那一列，并列时
 * 取左边的。同一次分好几块时（照一个地址打开几块），还没画出来的面板量不到高度，就当它很高，下一块去别的列。
 */
function place(open: readonly Opened[], count: number, heights: number[]): Opened[] {
  const tall = [...heights]
  return open.map((item) => {
    if (item.col !== null && item.col < count) return item
    const col = tall.indexOf(Math.min(...tall))
    tall[col] += 1e6
    return { ...item, col }
  })
}

/** 列数变了：照打开的先后，把每一块面板放进当时最矮的一列（用面板此刻的高度）。 */
function rearrange(
  open: readonly Opened[],
  count: number,
  heightOf: (id: string) => number,
): Opened[] {
  const tall = Array.from({ length: count }, () => 0)
  return open.map((item) => {
    const col = tall.indexOf(Math.min(...tall))
    tall[col] += heightOf(item.id) || 1e6
    return { ...item, col }
  })
}

/**
 * 列：列数由 CSS 定（auto-fill 按容器宽度与行宽），从尺上读出来，并把面板分进列里、写回地址。第一次量到列数之前
 * 不画面板，免得先画在错的列里再跳。
 */
function useColumns(open: readonly Opened[]) {
  const grid = useRef<HTMLDivElement>(null)
  const ruler = useRef<HTMLDivElement>(null)
  const [count, setCount] = useState<number | null>(null)
  useLayoutEffect(() => {
    const element = ruler.current
    if (element === null) return
    const measure = () =>
      setCount(
        Math.max(
          1,
          getComputedStyle(element).gridTemplateColumns.split(' ').filter(Boolean).length,
        ),
      )
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const laidOutFor = useRef<number | null>(null)
  // 每个列数上一次的排法：列数变回一个排过的列数时回到那时的样子，窗口或侧栏来回一次，面板都回原处。
  // 只活在这一页里，地址照旧只写此刻的排法。
  const arranged = useRef(new Map<number, readonly Opened[]>())
  useLayoutEffect(() => {
    if (count === null) return
    const resized = laidOutFor.current !== null && laidOutFor.current !== count
    laidOutFor.current = count
    const heightOf = (id: string) =>
      grid.current?.querySelector<HTMLElement>(`[data-panel="${CSS.escape(id)}"]`)?.offsetHeight ??
      0
    const columnHeights = (items: readonly Opened[]) => {
      const heights = Array.from({ length: count }, () => 0)
      for (const { id, col } of items) if (col !== null && col < count) heights[col] += heightOf(id)
      return heights
    }
    if (resized) {
      const before = arranged.current.get(count)
      if (before === undefined) {
        setOpen(rearrange(open, count, heightOf))
      } else {
        // 其间关掉的不在 open 里；其间新开的那时没有列，照常去最矮的列。
        const cols = new Map(before.map(({ id, col }) => [id, col]))
        const restored = open.map((item) => ({ ...item, col: cols.get(item.id) ?? null }))
        setOpen(place(restored, count, columnHeights(restored)))
      }
    } else if (open.some(({ col }) => col === null || col >= count)) {
      setOpen(place(open, count, columnHeights(open)))
    } else {
      arranged.current.set(count, open)
    }
  }, [count, open])

  return { grid, ruler, count }
}

export function Inspector({ open }: { open: readonly Opened[] }) {
  const directory = useDirectory()
  /*
   * 同一个身份可能关掉以后又打开（伙伴按名字续上）。结束的面板停在它那一生的最终状态；目录里这个身份的一生
   * 与它不同，就是新的一个，换一块新面板去持有。比一生只看是否相同就够：目录与面板的帧在同一条流里，旧一生的
   * 结束先于之后的目录到达（Hypermorph 的“同一个身份，先后几生”），结束以后读到的目录不会再列着那个旧的一生。
   */
  const [ended, setEnded] = useState<Record<string, ObjectLife | null>>({})
  const [generation, setGeneration] = useState<Record<string, number>>({})
  const reopened = Object.entries(ended)
    .filter(([id, life]) =>
      directory?.some((object) => object.object_id === id && !sameLife(object.life ?? null, life)),
    )
    .map(([id]) => id)
  // 换代由目录与结束标记共同决定；条件成立时只调整当前组件，子面板提交前即得到新 key。
  if (reopened.length > 0) {
    setGeneration((current) => ({
      ...current,
      ...Object.fromEntries(reopened.map((id) => [id, (current[id] ?? 0) + 1])),
    }))
    setEnded((current) =>
      Object.fromEntries(Object.entries(current).filter(([id]) => !reopened.includes(id))),
    )
  }

  const { grid, ruler, count } = useColumns(open)
  const close = (id: string) => setOpen(open.filter((item) => item.id !== id))
  // 还没分到列的（新打开的）等分好再画。列超出此刻列数的（列数刚变少）照旧画着、暂时放进最后一列，等重排在同一次
  // 绘制之前给它新的列：从树里拿掉就是卸载。
  const placed =
    count === null
      ? []
      : open.flatMap(({ id, col }) => (col === null ? [] : [{ id, col: Math.min(col, count - 1) }]))
  return (
    <div data-screen="inspector" style={{ '--panel-gap': '1rem' } as CSSProperties}>
      {open.length === 0 && (
        <p className="text-sm text-muted-foreground">
          {directory === null
            ? '正在读宿主里的对象…'
            : directory.length === 0
              ? '宿主里还没有对象。对象打开以后会出现在侧栏的对象列表里。'
              : '在侧栏的对象列表里选一个对象，打开它的面板。'}
        </p>
      )}
      <div ref={ruler} aria-hidden className="grid" style={RULER} />
      <div ref={grid} data-columns={count ?? ''} className="grid" style={PANELS}>
        {placed.map(({ id, col }) => (
          <Panel
            key={`${id}#${generation[id] ?? 0}`}
            id={id}
            column={col}
            onClose={() => close(id)}
            onEnded={(life) =>
              setEnded((current) => (id in current ? current : { ...current, [id]: life }))
            }
          />
        ))}
      </div>
    </div>
  )
}
