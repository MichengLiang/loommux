/*
 * 批量回收（docs/explanation/recycling.rst 的“最后操作与回收”）：照一组的筛选选中一批，确认以后逐个回收；同一个筛选也能存成
 * 那一组的自动回收。看板按有没有人声明过在场分两组（同一份设计的“在场”），每组一条筛选栏（ConditionBar）；选中与回收全页
 * 只有一份（RecycleSelected）：选中的可以来自两组，确认框一并说出来。
 *
 * 哪些行合筛选，问看板的 select（keeper/selection.py）：页面不自己判，与守护者的自动回收是同一条规则。存成自动回收时，没有时间
 * 的筛选由守护者拒收，这里照原话报出来，也不在页面上另写一遍。回收时每个都带上页面看到的最后操作（seen；在场只是给管理员
 * 看的信号，不进核对）：按下之前有人
 * 用过它，kernel 在锁里核对、拒绝，这里照原话报出来（recycle.ts，与 kernel 卡片的回收同一条路）。
 */
import { invokeCommand } from '@hypermorph/state'
import { AnimatePresence, motion } from 'motion/react'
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
import { useIsMobile } from '@/hooks/use-mobile'

import { descendantsOf } from './group'
import { recycleSeen } from './recycle'

export interface Idleness {
  status: string
  touched: string
  running: boolean
}

export type Running = 'exclude' | 'include' | 'only'

/** selection.Group：这一家有没有人声明过在场。没声明过是没有信号，不是人走了，所以两组看的时间不同。 */
export type Group = 'declared' | 'undeclared'

/** selection.Filter：三项都写，不按的写 null。离开多久只对有声明的一组；对另一组写它，守护者拒收。 */
export interface Condition {
  idle_minutes: number | null
  away_minutes: number | null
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
      done.push({
        name,
        text: (await recycleSeen(name, row.touched, { caller, baseUrl })) ?? '收了',
      })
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
  // 回收一个 kernel 带走它整组（docs/explanation/recycling.rst 的“一组 kernel”）：没选上、却会随之回收的孩子，在这里说出来。
  const names = rows.map(([name]) => name)
  const picked = new Set(chosen.map(([name]) => name))
  const along = [...new Set(chosen.flatMap(([name]) => descendantsOf(names, name)))].filter(
    (name) => !picked.has(name),
  )
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogTrigger
        /*
          可见文本是「回收」，名字仍是「回收选中的（N）」：条上已经写着「已选 N 个」，
          按钮再说一遍数字就是同一句话说了两遍。aria-label 覆盖可见文本，所以读屏与
          e2e 拿到的名字不变，只有眼睛看到的那几个字短了。
        */
        render={
          <Button
            variant="destructive"
            aria-label={`回收选中的（${chosen.length}）`}
            disabled={chosen.length === 0 || busy}
          />
        }
      >
        回收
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

/**
 * 选中才出现的操作条。
 *
 * 常驻的话它永远是「回收选中的（0）」：一个禁用但画成红色的按钮，占着筛选行的位置，
 * 又不说明任何事。只有真的选中了什么，它才从底边浮上来。它是 overlay、不参与流，
 * 所以勾选与取消勾选都不会移动表里任何一行（壳的「不要因为出现了什么而把用户刚点的
 * 东西挤走」）。
 *
 * fixed 而不是 sticky：内容列是 overflow-y-auto，sticky 的元素只会在它本该在的流位置
 * 附近粘住，内容短的时候根本浮不起来；要做到「始终浮在可视底部」，只能相对视口定位。
 * 左边避开侧栏的宽度（--shell-width 由 use-panel-motion 每帧写，拖拽时跟着走；接缝
 * 8px），窄屏时侧栏是抽屉、不在布局里，于是从 0 开始居中。
 *
 * 动效只解释「它从底边来」：transform 与 opacity。**时长与曲线不在这里写**——ShellMotion
 * 的 MotionConfig 已经写着 `--dur-move`（240ms）与 `--ease-standard` 这同一组数（Motion
 * 读不到 CSS 变量，所以那一处是 JS 侧唯一的副本）；在这里再写一遍就成了第三份。减弱动效
 * 也在那里统一处理。
 */
function FloatingBar({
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
  const isMobile = useIsMobile()
  return (
    <AnimatePresence>
      {chosen.length === 0 ? null : (
        <motion.div
          initial={{ opacity: 0, y: 16 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 16 }}
          className="pointer-events-none fixed bottom-6 z-30 flex justify-center"
          style={{ left: isMobile ? 0 : 'calc(var(--shell-width) + 8px)', right: 0 }}
        >
          <div className="bg-popover pointer-events-auto flex items-center gap-3 rounded-full border px-3 py-2 shadow-lg">
            <span className="text-sm">已选 {chosen.length} 个</span>
            <Confirm rows={rows} chosen={chosen} busy={busy} onConfirm={onConfirm} />
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}

/** 一组筛选的两种用法：照它选中（问看板的 select），或把它存成这一组的自动回收（daemon 的 set_recycle_when）。说明一句话报在下面。 */
function useCondition(group: Group, onSelect: (names: ReadonlySet<string>) => void) {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [said, setSaid] = useState<string | null>(null)
  const pick = async (condition: Condition) => {
    try {
      const { value } = await invokeCommand(
        'board',
        'select',
        { group, condition },
        { caller, baseUrl },
      )
      const picks = value as unknown as readonly { name: string }[]
      onSelect(new Set(picks.map((row) => row.name)))
      setSaid(picks.length === 0 ? '没有合这个筛选的' : null)
    } catch (error) {
      setSaid(commandFailure(error).message)
    }
  }
  const keep = async (condition: Condition) => {
    try {
      await invokeCommand('daemon', 'set_recycle_when', { group, condition }, { caller, baseUrl })
      setSaid('存成了这一组的自动回收')
    } catch (error) {
      setSaid(commandFailure(error).message)
    }
  }
  return { said, pick, keep }
}

/** 输入框里的分钟数：空着是不按它（null），其余至少 1。 */
const minutesOf = (text: string): number | null =>
  text === '' ? null : Math.max(1, Math.floor(Number(text)) || 1)

/** 一项“超过多少分钟”：标签、数字框与单位。id 带上组名：两组的筛选栏同在一页。 */
function Minutes({
  id,
  label,
  value,
  onChange,
}: {
  id: string
  label: string
  value: string
  onChange: (value: string) => void
}) {
  return (
    <div className="grid gap-1">
      <Label htmlFor={id} className="text-muted-foreground text-sm">
        {label}
      </Label>
      <div className="flex items-center gap-1.5">
        <Input
          id={id}
          type="number"
          min={1}
          placeholder="不限"
          value={value}
          onChange={(event) => onChange(event.target.value)}
          className="w-24 tabular-nums"
        />
        <span className="text-muted-foreground text-sm">分钟</span>
      </div>
    </div>
  )
}

/**
 * 一组的筛选栏。有声明的一组先看离开多久（默认 30 分钟），最后操作默认不按；没声明的一组只有最后操作（默认 30 分钟）。
 * 两组的默认值不同，是因为它们最该看的时间不同；值本身由守护者判。
 */
export function ConditionBar({
  group,
  onSelect,
}: {
  group: Group
  onSelect: (names: ReadonlySet<string>) => void
}) {
  const declared = group === 'declared'
  const [idle, setIdle] = useState(declared ? '' : '30')
  const [away, setAway] = useState('30')
  const [running, setRunning] = useState<Running>('exclude')
  const { said, pick, keep } = useCondition(group, onSelect)
  const condition: Condition = {
    idle_minutes: minutesOf(idle),
    away_minutes: declared ? minutesOf(away) : null,
    running,
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        {declared ? (
          <Minutes id={`away-minutes-${group}`} label="离开超过" value={away} onChange={setAway} />
        ) : null}
        <Minutes
          id={`idle-minutes-${group}`}
          label="最后操作超过"
          value={idle}
          onChange={setIdle}
        />
        <div className="grid gap-1">
          <span className="text-muted-foreground text-sm">在跑的</span>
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
      </div>
      {said === null ? null : <output className="block text-sm">{said}</output>}
    </div>
  )
}

/** 选中的那些：结果报在这里，浮动条在选中时出现。全页一份，选中的可以来自两组。 */
export function RecycleSelected({ rows, selected, onSelect }: Props) {
  const { busy, results, recycle } = useRecycle()
  const chosen = rows.filter(([name]) => selected.has(name))
  return (
    <>
      <Results results={results} />
      <FloatingBar
        rows={rows}
        chosen={chosen}
        busy={busy}
        onConfirm={() => void recycle(chosen).then(() => onSelect(new Set()))}
      />
    </>
  )
}
