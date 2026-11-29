/*
 * “最近一格”那一块还能往回翻：这一生每一格的代码与原文（kernel 对象的只读命令 history；docs/explanation/design.rst 的“Agent
 * 那扇门与自己的页面”）。槽位是覆盖式的，后来的格子一来，上一格在页面上就没有了；门那一侧早就在被覆盖时替 Agent 从历史里
 * 取回那一格（waiting.py 的 _recalled），人这一侧到这次才有同一个出口。
 *
 * 一次取全部：history 只有 first / last / ticket 三个参数，没有“只列号”的模式，要列出这一生的全部格子号，就只能连每一格的
 * 完整输出一起取回来。所以取一次缓存在这里，点开哪一张只渲染那一格；别人交格子时历史会变，索引旁给一个刷新。
 */
import type { FieldView } from '@hypermorph/view'
import { useState } from 'react'

import type { Live } from '@/components/live/use-live'
import { Button } from '@/components/ui/button'

import { CellBlock, type CellSource } from './cell-block'
import type { Cell, Entry } from './kernel'

/**
 * 说明那一行：格子号只在一条命里唯一（重启以后 IPython 从 In [1] 重数），历史随这一生，重启与回收就删掉。不写这一句，
 * 人会以为这是永久档案，拿着 In [3] 去找一条别的命里的格子。
 *
 * 区间是取回来才有的：按下的那一下，前一句与最后一句已经说得出口，就先写出来，区间到了再补上。这一行会长一次，但读者
 * 按下“历史”的那一刻就知道翻的是谁的哪一生；整行等取回来再出现只是把同一段空白换成另一次跳动，而且取失败时解释那个
 * 提示也要靠这两句说清是什么语境。
 */
function Caption({ launch, entries }: { launch: number | null; entries: readonly Entry[] | null }) {
  const first = entries?.[0]
  const last = entries?.[entries.length - 1]
  return (
    <p className="text-muted-foreground flex flex-wrap gap-x-2 text-sm">
      {launch === null ? null : <span>第 {launch} 次拉起</span>}
      {first === undefined || last === undefined ? null : (
        <span>
          In[{first.number}]–In[{last.number}]
        </span>
      )}
      <span>重启或回收时删掉</span>
    </p>
  )
}

/** 索引：这一生每一格一个按钮。索引是按下“历史”那一刻的样子，之后别人交了格子要刷新。 */
function Index({
  entries,
  chosen,
  current,
  busy,
  onChoose,
  onRefresh,
}: {
  entries: readonly Entry[]
  chosen: number | null
  current: number | null
  busy: boolean
  onChoose: (number: number) => void
  onRefresh: () => void
}) {
  if (entries.length === 0)
    return <p className="text-muted-foreground text-sm">这一生还没有格子进历史</p>
  return (
    <div className="flex flex-wrap items-center gap-1">
      {entries.map((entry, index) => {
        const looking = entry.number === (chosen ?? current)
        return (
          <Button
            key={entry.number}
            variant={looking ? 'secondary' : 'ghost'}
            size="sm"
            aria-pressed={looking}
            aria-label={`第 ${entry.number} 格（${entry.ticket ?? '没有票号'}）`}
            onClick={() => onChoose(entry.number)}
          >
            In [{entry.number}]
            {index === entries.length - 1 ? (
              <span className="text-muted-foreground">此刻</span>
            ) : null}
          </Button>
        )
      })}
      <Button variant="ghost" size="sm" disabled={busy} onClick={onRefresh}>
        刷新
      </Button>
    </div>
  )
}

/** 翻开以后在代码块上方的那一段：说明、失败的原话、索引。 */
function Panel({
  entries,
  launch,
  failure,
  busy,
  chosen,
  current,
  onChoose,
  onRefresh,
}: {
  entries: readonly Entry[] | null
  launch: number | null
  failure: string | null
  busy: boolean
  chosen: number | null
  current: number | null
  onChoose: (number: number) => void
  onRefresh: () => void
}) {
  return (
    <div className="space-y-2">
      <Caption launch={launch} entries={entries} />
      {failure === null ? null : (
        <p role="alert" className="text-destructive text-sm">
          {failure}
        </p>
      )}
      {entries === null ? (
        busy ? (
          <p className="text-muted-foreground text-sm">正在翻这一生的历史…</p>
        ) : null
      ) : (
        <Index
          entries={entries}
          chosen={chosen}
          current={current}
          busy={busy}
          onChoose={onChoose}
          onRefresh={onRefresh}
        />
      )}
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

/**
 * 这一生的历史在这个页面里的状态：翻开、取回来、正看着哪一格、刷新。取数就是一次 history 命令：它只读，交回这一生每一格
 * 的输入与完整输出，是页面能拿到的最完整的一份。
 */
function useHistory(live: Live) {
  const [entries, setEntries] = useState<readonly Entry[] | null>(null)
  const [chosen, setChosen] = useState<number | null>(null)
  const [open, setOpen] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const load = async () => {
    const command = live.view?.commands.find((candidate) => candidate.name === 'history')
    if (command === undefined) {
      setFailure('对象上没有 history 命令，翻不了历史')
      return
    }
    setBusy(true)
    const outcome = await live.invoke(command, {})
    setBusy(false)
    if (!outcome.ok) {
      setFailure(outcome.message)
      return
    }
    setFailure(null)
    setEntries(outcome.value as Entry[])
  }

  return {
    entries,
    chosen,
    /** 正看着的那一格历史；看着此刻时为 null。 */
    looking: chosen === null ? null : (entries?.find((item) => item.number === chosen) ?? null),
    open,
    failure,
    busy,
    toggle: () => {
      if (open) {
        setOpen(false)
        setChosen(null)
        return
      }
      setOpen(true)
      if (entries === null) void load()
    },
    choose: setChosen,
    now: () => setChosen(null),
    reload: () => void load(),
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
  const history = useHistory(live)
  const cell = (slot?.value ?? null) as Cell | null
  const entry = history.looking
  if (cell === null && entry === null) return null
  const current = cell?.number ?? null
  const source: CellSource =
    entry === null ? { kind: 'live', slot, output } : { kind: 'entry', entry }
  /**
   * 索引里“此刻”那一格就是槽位里这一格：点它就是回到此刻。当成历史里的另一格画，状态与耗时凭空没了；还在跑的那一格更糟
   * ——历史库要等它结束才写输出，点开是空的。
   */
  const choose = (number: number) => {
    if (number === current) history.now()
    else history.choose(number)
  }
  const above = !history.open ? null : (
    <Panel
      entries={history.entries}
      launch={launch}
      failure={history.failure}
      busy={history.busy}
      chosen={history.chosen}
      current={current}
      onChoose={choose}
      onRefresh={history.reload}
    />
  )
  return (
    <CellBlock
      source={source}
      aside={
        <Actions
          open={history.open}
          historical={entry !== null}
          onToggle={history.toggle}
          onNow={history.now}
        />
      }
      above={above}
    />
  )
}
