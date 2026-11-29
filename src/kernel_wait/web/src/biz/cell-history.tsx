/*
 * “最近一格”那一块还能往回翻：这一生每一格的代码与原文（kernel 对象的只读命令 history；docs/explanation/design.rst 的“Agent
 * 那扇门与自己的页面”）。槽位是覆盖式的，后来的格子一来，上一格在页面上就没有了；门那一侧早就在被覆盖时替 Agent 从历史里
 * 取回那一格（waiting.py 的 _recalled），人这一侧到这次才有同一个出口。
 *
 * 索引不取数：格子号是连续的 1..N，N 就是槽位上的 cell.number（卡片上 In [n] 用的同一个数），这一生有哪几格由它推出来，
 * 不必先把格子取回来。history 交回的却是每一格的完整输出——整条命一次取回时，一格打印了两千行就是上万字节（实测三格
 * 19,156 字节；只取一格 69 字节）。所以点哪一格才取哪一格（first=n, last=n），同一个号取了就不再取。
 *
 * 唯一的例外是打开面板时那一次 history(n, n)：槽位上的号不一定属于这一生。restart 只清票号与格子号的对照，不清槽位
 * （kernel.py 的 restart），所以重启以后槽位上挂着的是上一生的格子，照着它画索引就会把上一生的号写成本次的区间。一次
 * 84 字节的探测换掉这一整类撒谎；答回来的一格顺手进缓存，等它不再是 latest、成了“从前的号”，点它时省一次往返。
 */
import type { FieldView } from '@hypermorph/view'
import { type ReactNode, useState } from 'react'

import type { Live } from '@/components/live/use-live'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'

import { CellBlock, Head } from './cell-block'
import type { Cell, Entry } from './kernel'
import { lookedAt, useLook } from './look'
import { useProbe } from './probe'

/** 索引一次画几格：N 上万也不能画 N 个按钮。 */
const WINDOW = 20

/**
 * 说明那一行：格子号只在一条命里唯一（重启以后 IPython 从 In [1] 重数），历史随这一生，重启与回收就删掉。不写这一句，
 * 人会以为这是永久档案，拿着 In [3] 去找一条别的命里的格子。
 *
 * 区间一开始就是全的：两头都不必等取数——格子号从 1 到槽位上的 N 是连续的，第几个号就是第几格；N 来自槽位，不是取回来
 * 的历史。只有一格时写 In[1]：In[1]–In[1] 是在同一个号上写两遍。
 *
 * 包成有名字的 section（有名字的 section 就是 region）：卡片头部也写着第几次拉起，两处说同一句话，钉在整张卡上的断言
 * 在说明行丢了这句时照样绿——所以这一段要有自己的名字，断言才钉得住。
 */
function Caption({ launch, latest }: { launch: number | null; latest: number | null }) {
  return (
    <section
      aria-label="这一生的历史"
      className="text-muted-foreground flex flex-wrap gap-x-2 text-sm"
    >
      {launch === null ? null : <span>第 {launch} 次拉起</span>}
      {latest === null ? null : <span>{latest === 1 ? 'In[1]' : `In[1]–In[${latest}]`}</span>}
      <span>重启或回收时删掉</span>
    </section>
  )
}

/** 直接给号：跳到那一格，并且把它取回来。 */
function Jump({ onJump }: { onJump: (number: number) => void }) {
  const [wanted, setWanted] = useState('')
  return (
    <form
      className="flex items-center gap-1"
      onSubmit={(event) => {
        event.preventDefault()
        const number = Number.parseInt(wanted, 10)
        if (Number.isInteger(number)) onJump(number)
        setWanted('')
      }}
    >
      <Input
        aria-label="跳到第几格"
        inputMode="numeric"
        className="h-7 w-16"
        value={wanted}
        onChange={(event) => setWanted(event.target.value)}
      />
      <Button type="submit" variant="ghost" size="sm">
        跳到
      </Button>
    </form>
  )
}

/**
 * 索引：这一生的格子号，一次一窗（[start, end]）。“更早”“更新”各移一窗，“跳到”直接给号；N 上万也只是这些按钮。
 *
 * “此刻”只标槽位里这一格：窗口退到从前时一个都没有；槽位里那一格没有号（还排着队、被中止）时整排都不画，也一个都没有。
 */
function Index({
  latest,
  chosen,
  start,
  end,
  busy,
  note,
  refreshable,
  onChoose,
  onEarlier,
  onLater,
  onJump,
  onRefresh,
}: {
  latest: number | null
  chosen: number | null
  start: number
  end: number
  busy: boolean
  note: string
  refreshable: boolean
  onChoose: (number: number) => void
  onEarlier: () => void
  onLater: () => void
  onJump: (number: number) => void
  onRefresh: () => void
}) {
  if (latest === null)
    return (
      <div className="flex flex-wrap items-center gap-1">
        <p className="text-muted-foreground text-sm">{note}</p>
        <Button variant="ghost" size="sm" disabled={busy || !refreshable} onClick={onRefresh}>
          刷新
        </Button>
      </div>
    )
  const numbers = Array.from({ length: end - start + 1 }, (_, offset) => start + offset)
  return (
    <div className="flex flex-wrap items-center gap-1">
      <Button variant="ghost" size="sm" disabled={start === 1} onClick={onEarlier}>
        更早
      </Button>
      {numbers.map((number) => {
        const looking = number === (chosen ?? latest)
        return (
          <Button
            key={number}
            variant={looking ? 'secondary' : 'ghost'}
            size="sm"
            aria-pressed={looking}
            aria-label={`第 ${number} 格`}
            onClick={() => onChoose(number)}
          >
            In [{number}]
            {number === latest ? <span className="text-muted-foreground">此刻</span> : null}
          </Button>
        )
      })}
      <Button variant="ghost" size="sm" disabled={end === latest} onClick={onLater}>
        更新
      </Button>
      <Jump onJump={onJump} />
      <Button variant="ghost" size="sm" disabled={busy || !refreshable} onClick={onRefresh}>
        刷新
      </Button>
    </div>
  )
}

/** 翻开以后在代码块上方的那一段：说明、失败的原话、索引。 */
function Panel({
  launch,
  latest,
  failure,
  busy,
  chosen,
  start,
  end,
  note,
  refreshable,
  onChoose,
  onEarlier,
  onLater,
  onJump,
  onRefresh,
}: {
  launch: number | null
  latest: number | null
  failure: string | null
  busy: boolean
  chosen: number | null
  start: number
  end: number
  note: string
  refreshable: boolean
  onChoose: (number: number) => void
  onEarlier: () => void
  onLater: () => void
  onJump: (number: number) => void
  onRefresh: () => void
}) {
  return (
    <div className="space-y-2">
      <Caption launch={launch} latest={latest} />
      {failure === null ? null : (
        <p role="alert" className="text-destructive text-sm">
          {failure}
        </p>
      )}
      <Index
        latest={latest}
        chosen={chosen}
        start={start}
        end={end}
        busy={busy}
        note={note}
        refreshable={refreshable}
        onChoose={onChoose}
        onEarlier={onEarlier}
        onLater={onLater}
        onJump={onJump}
        onRefresh={onRefresh}
      />
    </div>
  )
}

/** 标题行右端：翻历史，与正看着某一格历史时的“回到此刻”。 */
function Actions({
  open,
  historical,
  onToggle,
  onNow,
}: {
  open: boolean
  historical: boolean
  onToggle: () => void
  onNow: () => void
}) {
  return (
    <>
      <Button variant="ghost" size="sm" aria-expanded={open} onClick={onToggle}>
        历史
      </Button>
      {historical ? (
        <Button variant="ghost" size="sm" onClick={onNow}>
          回到此刻
        </Button>
      ) : null}
    </>
  )
}

/*
 * 点了一格，历史里那一格却还没有东西：还在取，或者这一生根本没有它。这一块不冒充此刻那一格——点了第 1 格却原地画着第 7
 * 格，比一句“正在取”更让人以为点错了。
 */
function Away({
  number,
  waiting,
  failed,
  aside,
  above,
}: {
  number: number
  waiting: boolean
  failed: boolean
  aside?: ReactNode
  above?: ReactNode
}) {
  return (
    <section aria-label="取自历史" className="space-y-2">
      <Head aside={aside}>
        <span className="text-primary font-semibold">In [{number}]</span>
      </Head>
      {above}
      <p className="text-muted-foreground text-sm">
        {!waiting
          ? `这一生没有 In[${number}] 这一格（被中止，或属于上一生）。`
          : failed
            ? `In[${number}] 这一格没有取回来：上面是原话。`
            : `正在从历史里取 In[${number}] 这一格…`}
      </p>
    </section>
  )
}

/** 索引的窗口：anchor 是窗口的最后一格，null 是跟着槽位走。 */
function useWindow(latest: number | null, jumpTo: (number: number) => void) {
  const [anchor, setAnchor] = useState<number | null>(null)
  const end = latest === null ? 0 : Math.min(anchor ?? latest, latest)
  const start = Math.max(1, end - WINDOW + 1)
  return {
    start,
    end,
    /** 往回移一窗。 */
    earlier: () => setAnchor(Math.max(1, end - WINDOW)),
    /** 往前移一窗；移到头以后跟着槽位走。 */
    later: () => {
      if (latest === null) return
      const next = end + WINDOW
      setAnchor(next >= latest ? null : next)
    },
    /** 直接给号：窗口挪到那一格收尾，并把它取回来。 */
    jump: (number: number) => {
      if (latest === null) return
      const wanted = Math.max(1, Math.min(number, latest))
      setAnchor(wanted)
      jumpTo(wanted)
    },
  }
}

/**
 * 这一生的历史在这个页面里的状态：翻开、正看着哪一格、窗口退到哪儿、取回来过哪几格。取数一次只取一格（history 的
 * first 与 last 都是那一格），按号缓存在这里；索引由槽位的格子号推出，只问一次“这个号属于这一生吗”。
 */
function useHistory(live: Live, launch: number | null, slotNumber: number | null) {
  const [open, setOpen] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const { here, at, remember } = useLook(launch)
  const command = live.view?.commands.find((candidate) => candidate.name === 'history')
  const { invoke } = live
  const probe = useProbe({ live, launch, slotNumber, open, remember })
  /** 这一生画得出来的最后一个号：槽位上的号属于这一生时才画得出来。 */
  const latest = probe.fate === 'this-life' ? slotNumber : null

  const load = async (number: number) => {
    if (command === undefined) {
      setFailure('对象上没有 history 命令，翻不了历史')
      return
    }
    setBusy(true)
    const outcome = await invoke(command, { first: number, last: number })
    setBusy(false)
    if (!outcome.ok) {
      setFailure(outcome.message)
      return
    }
    setFailure(null)
    const entries = outcome.value as Entry[]
    remember(number, entries[0] ?? null)
  }

  const choose = (number: number) => {
    // 槽位里这一格就是此刻：点它就是回到此刻，不能当成历史里的另一格去取——历史库要等它结束才写输出。
    if (number === latest) {
      at(null)
      return
    }
    const known = here.byNumber.has(number)
    at(number)
    setFailure(null)
    if (!known) void load(number)
  }

  const window = useWindow(latest, choose)
  return {
    open,
    failure,
    busy,
    latest,
    chosen: here.chosen,
    looked: lookedAt(here.chosen, here.byNumber),
    start: window.start,
    end: window.end,
    /** 槽位上这个号没法画成索引的那一句话：还没有号、只属于上一生，或者还没答回来。 */
    note:
      slotNumber === null
        ? '这一格还没有格子号'
        : probe.fate === 'previous-life'
          ? '槽位上还是上一生的格子'
          : '正在认这个号属于哪一生',
    /** 刷新：正看着某一格时重取它；索引画不出来时重探一次。 */
    refreshable: here.chosen !== null || (latest === null && slotNumber !== null),
    toggle: () => {
      if (!open) {
        setOpen(true)
        return
      }
      setOpen(false)
      at(null)
    },
    choose,
    now: () => at(null),
    earlier: window.earlier,
    later: window.later,
    jump: window.jump,
    /** 刷新是“再来一次”：正看着某一格就重取它（当时可能还在跑、输出没写完），否则重问槽位上那个号。 */
    refresh: () => {
      if (here.chosen !== null) {
        void load(here.chosen)
        return
      }
      probe.ask()
      setFailure(null)
    },
  }
}

/**
 * 最近一格与它的历史：标题行右端一个“历史”，翻开以后在代码块上方是这一生的索引与说明；点某一格，这一块换成那一格
 * （代码与原文，头部写取自历史），再点“回到此刻”回到槽位里的那一格。
 */
export function RecentCell({
  live,
  slot,
  output,
  launch,
}: {
  live: Live
  slot: FieldView | undefined
  output: FieldView | undefined
  launch: number | null
}) {
  const cell = (slot?.value ?? null) as Cell | null
  /** 槽位上的格子号：索引由它推出，也由它认出“此刻”。 */
  const current = cell?.number ?? null
  const history = useHistory(live, launch, current)
  const aside = (
    <Actions
      open={history.open}
      historical={history.looked !== null}
      onToggle={history.toggle}
      onNow={history.now}
    />
  )
  const above = !history.open ? null : (
    <Panel
      launch={launch}
      latest={history.latest}
      failure={history.failure}
      busy={history.busy}
      chosen={history.chosen}
      start={history.start}
      end={history.end}
      note={history.note}
      refreshable={history.refreshable}
      onChoose={history.choose}
      onEarlier={history.earlier}
      onLater={history.later}
      onJump={history.jump}
      onRefresh={history.refresh}
    />
  )
  const looked = history.looked
  if (looked === null) {
    if (cell === null) return null
    return <CellBlock source={{ kind: 'live', slot, output }} aside={aside} above={above} />
  }
  if (looked.kind === 'entry')
    return <CellBlock source={{ kind: 'entry', entry: looked.entry }} aside={aside} above={above} />
  return (
    <Away
      number={looked.number}
      waiting={looked.kind === 'waiting'}
      failed={history.failure !== null}
      aside={aside}
      above={above}
    />
  )
}
