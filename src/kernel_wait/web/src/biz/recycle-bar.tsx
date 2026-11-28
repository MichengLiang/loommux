/*
 * 批量回收（docs/explanation/design.rst 的“最后操作与回收”）：照一个筛选选中一批，确认以后逐个回收；同一个筛选也能存成
 * 自动回收。
 *
 * 哪些行合筛选，问看板的 select（selection.py）：页面不自己判，与守护者的自动回收是同一条规则。存成自动回收时，没有时间
 * 的筛选由守护者拒收，这里照原话报出来，也不在页面上另写一遍。回收时每个都带上页面看到的最后操作（seen）：按下之前有人
 * 用过它，kernel 在锁里核对、拒绝，这里照原话报出来。seen 原样传行上收到的字符串：Python 的 ISO 带微秒，经 Date 往返只剩
 * 毫秒，就对不上了。
 */
import { invokeCommand } from '@hypermorph/state'
import { useState } from 'react'

import { commandFailure } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'

import { descendantsOf } from './group'

export interface Idleness {
  status: string
  touched: string
  running: boolean
}

export type Running = 'exclude' | 'include' | 'only'

/** selection.Filter：最后操作超过多少分钟（null 是不按时间），在跑的怎样对待。 */
export interface Condition {
  idle_minutes: number | null
  running: Running
}

const RUNNING: readonly (readonly [Running, string])[] = [
  ['exclude', '不选'],
  ['include', '也选'],
  ['only', '只选'],
]

interface Result {
  name: string
  text: string
}

type Chosen = readonly (readonly [string, Idleness])[]

interface Props {
  rows: Chosen
  selected: ReadonlySet<string>
  onSelect: (names: ReadonlySet<string>) => void
}

/** 逐个回收选中的：各自的结果各自报，一个被拒不拦着下一个。 */
function useRecycle() {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useState<readonly Result[]>([])
  const recycle = async (chosen: Chosen) => {
    setBusy(true)
    const done: Result[] = []
    for (const [name, row] of chosen) {
      try {
        await invokeCommand(name, 'recycle', { seen: row.touched }, { caller, baseUrl })
        done.push({ name, text: '收了' })
      } catch (error) {
        done.push({ name, text: commandFailure(error).message })
      }
    }
    setResults(done)
    setBusy(false)
  }
  return { busy, results, recycle }
}

function Confirm({
  rows,
  chosen,
  busy,
  onConfirm,
}: {
  rows: Chosen
  chosen: Chosen
  busy: boolean
  onConfirm: () => void
}) {
  // 受控：按下“回收”就关上，结果在表上方报出来（对话框开着时，它后面的页面对读屏与测试都是隐去的）。
  const [open, setOpen] = useState(false)
  // 回收一个 kernel 带走它整组（docs/explanation/design.rst 的“一组 kernel”）：没选上、却会随之回收的孩子，在这里说出来。
  const names = rows.map(([name]) => name)
  const picked = new Set(chosen.map(([name]) => name))
  const along = [...new Set(chosen.flatMap(([name]) => descendantsOf(names, name)))].filter(
    (name) => !picked.has(name),
  )
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogTrigger
        render={<Button variant="destructive" disabled={chosen.length === 0 || busy} />}
      >
        回收选中的（{chosen.length}）
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>回收这 {chosen.length} 个 kernel？这件事撤不回来</AlertDialogTitle>
          <AlertDialogDescription className="font-mono wrap-anywhere">
            {chosen.map(([name]) => name).join('、')}
          </AlertDialogDescription>
          {along.length === 0 ? null : (
            <AlertDialogDescription className="wrap-anywhere">
              连同 {along.length} 个子 kernel：<span className="font-mono">{along.join('、')}</span>
            </AlertDialogDescription>
          )}
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>再想想</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            onClick={() => {
              setOpen(false)
              onConfirm()
            }}
          >
            回收
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function Results({ results }: { results: readonly Result[] }) {
  if (results.length === 0) return null
  return (
    <ul aria-label="回收的结果" className="text-sm">
      {results.map((result) => (
        <li key={result.name}>
          <span className="font-mono">{result.name}</span>：{result.text}
        </li>
      ))}
    </ul>
  )
}

/** 筛选的两种用法：照它选中（问看板的 select），或把它存成自动回收（daemon 的 set_recycle_when）。说明一句话报在下面。 */
function useCondition(onSelect: (names: ReadonlySet<string>) => void) {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [said, setSaid] = useState<string | null>(null)
  const pick = async (condition: Condition) => {
    try {
      const { value } = await invokeCommand('board', 'select', { condition }, { caller, baseUrl })
      const picks = value as unknown as readonly { name: string }[]
      onSelect(new Set(picks.map((row) => row.name)))
      setSaid(picks.length === 0 ? '没有合这个筛选的' : null)
    } catch (error) {
      setSaid(commandFailure(error).message)
    }
  }
  const keep = async (condition: Condition) => {
    try {
      await invokeCommand('daemon', 'set_recycle_when', { condition }, { caller, baseUrl })
      setSaid('存成了自动回收')
    } catch (error) {
      setSaid(commandFailure(error).message)
    }
  }
  return { said, pick, keep }
}

export function RecycleBar({ rows, selected, onSelect }: Props) {
  const [minutes, setMinutes] = useState('30')
  const [running, setRunning] = useState<Running>('exclude')
  const { busy, results, recycle } = useRecycle()
  const { said, pick, keep } = useCondition(onSelect)
  const chosen = rows.filter(([name]) => selected.has(name))
  const condition: Condition = {
    idle_minutes: minutes === '' ? null : Math.max(1, Math.floor(Number(minutes)) || 1),
    running,
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1">
          <Label htmlFor="idle-minutes" className="text-muted-foreground text-xs">
            最后操作超过（分钟，空着是不按时间）
          </Label>
          <Input
            id="idle-minutes"
            type="number"
            min={1}
            value={minutes}
            onChange={(event) => setMinutes(event.target.value)}
            className="w-24 tabular-nums"
          />
        </div>
        <div className="grid gap-1">
          <span className="text-muted-foreground text-xs">在跑的</span>
          <ToggleGroup
            multiple={false}
            size="sm"
            aria-label="在跑的"
            className="gap-0.5 rounded-lg bg-muted/60 p-0.5"
            value={[running]}
            // 再按一次已经按下的那一个会得到空数组：总有一个值，忽略它。
            onValueChange={([value]) => value && setRunning(value as Running)}
          >
            {RUNNING.map(([value, title]) => (
              <ToggleGroupItem key={value} value={value}>
                {title}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
        <Button variant="outline" onClick={() => void pick(condition)}>
          选中合筛选的
        </Button>
        <Button variant="outline" onClick={() => void keep(condition)}>
          设为自动回收
        </Button>
        <Confirm
          rows={rows}
          chosen={chosen}
          busy={busy}
          onConfirm={() => void recycle(chosen).then(() => onSelect(new Set()))}
        />
      </div>
      {said === null ? null : <output className="block text-sm">{said}</output>}
      <Results results={results} />
    </div>
  )
}
