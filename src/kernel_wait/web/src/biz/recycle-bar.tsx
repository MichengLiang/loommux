/*
 * 批量回收（docs/explanation/design.rst 的“最后操作与回收”）：按最后操作选中一批，确认以后逐个回收。
 *
 * 选中只读行上的 running 与 status（“在跑”在 Python 的 summary_of 里判，与自动回收同一条规则）。回收时每个都带上
 * 页面看到的最后操作（seen）：按下之前有人用过它，kernel 在锁里核对、拒绝，这里照原话报出来。seen 原样传行上收到的
 * 字符串：Python 的 ISO 带微秒，经 Date 往返只剩毫秒，就对不上了。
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

import { minutesSince } from './ago'

export interface Idleness {
  status: string
  touched: string
  running: boolean
}

interface Result {
  name: string
  text: string
}

type Chosen = readonly (readonly [string, Idleness])[]

interface Props {
  rows: Chosen
  selected: ReadonlySet<string>
  onSelect: (names: ReadonlySet<string>) => void
  now: number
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
  chosen,
  busy,
  onConfirm,
}: {
  chosen: Chosen
  busy: boolean
  onConfirm: () => void
}) {
  // 受控：按下“回收”就关上，结果在表上方报出来（对话框开着时，它后面的页面对读屏与测试都是隐去的）。
  const [open, setOpen] = useState(false)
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

export function RecycleBar({ rows, selected, onSelect, now }: Props) {
  const [minutes, setMinutes] = useState(30)
  const { busy, results, recycle } = useRecycle()
  const chosen = rows.filter(([name]) => selected.has(name))
  const pickIdle = () =>
    onSelect(
      new Set(
        rows.flatMap(([name, row]) =>
          !row.running && row.status !== 'stopping' && minutesSince(row.touched, now) >= minutes
            ? [name]
            : [],
        ),
      ),
    )
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1">
          <Label htmlFor="idle-minutes" className="text-muted-foreground text-xs">
            最后操作超过（分钟）
          </Label>
          <Input
            id="idle-minutes"
            type="number"
            min={1}
            value={minutes}
            onChange={(event) => setMinutes(Math.max(1, Number(event.target.value) || 1))}
            className="w-24 tabular-nums"
          />
        </div>
        <Button variant="outline" onClick={pickIdle}>
          选中最后操作超过 {minutes} 分钟的
        </Button>
        <Confirm
          chosen={chosen}
          busy={busy}
          onConfirm={() => void recycle(chosen).then(() => onSelect(new Set()))}
        />
      </div>
      <Results results={results} />
    </div>
  )
}
