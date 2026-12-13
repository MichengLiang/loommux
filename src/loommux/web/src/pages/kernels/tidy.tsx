/*
 * 清理闲置（docs/explanation/pages.rst 的“Kernel 列表”）：上面写条件，下面当场列出合条件的各台，勾着的一起回收。收完以后
 * 名单还在，每一行写着收了没有：收掉的是最后一台，表空了，结果也看得见。
 */
import { BrushCleaning } from 'lucide-react'
import { type ReactNode, useState } from 'react'

import { ago, useNow } from '@/biz/ago'
import type { BoardRows } from '@/biz/board'
import { Choice } from '@/biz/choice'
import { type Condition, isTimeless, RUNNING } from '@/biz/idle'
import { Minutes } from '@/biz/minutes'
import { sessionText } from '@/biz/presence'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'

import { type Candidate, type Outcomes, useCandidates, useRecycling } from './use-tidy'

const HALF_HOUR: Condition = { idle_minutes: 30, away_minutes: 30, running: 'exclude' }

function Part({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-1.5">
      <span className="text-muted-foreground text-sm">{label}</span>
      <div className="flex h-8 items-center">{children}</div>
    </div>
  )
}

function Conditions({
  condition,
  onChange,
}: {
  condition: Condition
  onChange: (condition: Condition) => void
}) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-x-6 gap-y-3">
        <Part label="最后操作超过">
          <Minutes
            label="最后操作超过"
            value={condition.idle_minutes}
            onValueChange={(idle_minutes) => onChange({ ...condition, idle_minutes })}
          />
        </Part>
        <Part label="会话断开超过">
          <Minutes
            label="会话断开超过"
            value={condition.away_minutes}
            onValueChange={(away_minutes) => onChange({ ...condition, away_minutes })}
          />
        </Part>
        <Part label="在跑的">
          <Choice
            label="在跑的"
            value={condition.running}
            options={RUNNING}
            onChoose={(running) => onChange({ ...condition, running })}
          />
        </Part>
      </div>
      <p className="text-muted-foreground text-sm">
        两个时间都写时，两样都要到。没有会话的只看最后操作。
      </p>
    </div>
  )
}

/** 一台随哪一台回收：名单里勾着的、它上面的那一台；没有就是自己收自己。 */
const carrierOf = (id: string, chosen: readonly Candidate[]) =>
  chosen.find((other) => id.startsWith(`${other.id}/`))?.id

/** 凭什么说它闲着，与回收时谁随着谁。 */
function Facts({
  candidate: { touched, row, along },
  carrier,
}: Pick<LineProps, 'candidate' | 'carrier'>) {
  const now = useNow()
  const said = [`最后操作 ${ago(touched, now)}`]
  if (row !== undefined) said.push(sessionText(row, now))
  if (row?.running) said.push(row.watching > 0 ? `${row.watching} 个监视在跑` : '正在执行')
  if (carrier !== undefined) said.push(`随 ${carrier} 一起回收`)
  else if (along.length > 0) said.push(`连同 ${along.join('、')}`)
  return <div className="text-muted-foreground wrap-anywhere tabular-nums">{said.join(' · ')}</div>
}

interface LineProps {
  candidate: Candidate
  /** 随哪一台回收。 */
  carrier: string | undefined
  checked: boolean
  /** undefined：还没有结果。 */
  outcome: string | null | undefined
  locked: boolean
  onCheck: (checked: boolean) => void
}

function Line({ candidate, carrier, checked, outcome, locked, onCheck }: LineProps) {
  const { id, row } = candidate
  const description = row?.description ?? ''
  return (
    <li className="flex items-start gap-3 px-3 py-2">
      <Checkbox
        className="mt-1"
        aria-label={`${id} ${description}`}
        checked={checked}
        disabled={locked || carrier !== undefined}
        onCheckedChange={onCheck}
      />
      <div className="min-w-0 flex-1 text-sm">
        <div className="truncate" title={description}>
          <span className="text-muted-foreground mr-1 font-mono tabular-nums">{id}</span>{' '}
          {description}
        </div>
        <Facts candidate={candidate} carrier={carrier} />
        {outcome && <div className="text-destructive-foreground wrap-anywhere">{outcome}</div>}
      </div>
      {outcome !== undefined && (
        <span className="shrink-0 text-sm">{outcome === null ? '已回收' : '没有收'}</span>
      )}
    </li>
  )
}

/** 名单上面说的那句：问不成、没有写时间、一台都没有。 */
function Nothing({ children, failed = false }: { children: string; failed?: boolean }) {
  return (
    <p
      role={failed ? 'alert' : undefined}
      className={`p-6 text-center text-sm ${failed ? 'text-destructive-foreground' : 'text-muted-foreground'}`}
    >
      {children}
    </p>
  )
}

function Lines({
  answer,
  chosen,
  outcomes,
  locked,
  onSkip,
}: {
  answer: ReturnType<typeof useCandidates>
  chosen: readonly Candidate[]
  outcomes: Outcomes
  locked: boolean
  onSkip: (id: string, skipped: boolean) => void
}) {
  if (answer === null) return null
  if ('failure' in answer) return <Nothing failed>{answer.failure}</Nothing>
  if (answer.candidates.length === 0) return <Nothing>没有合条件的 Kernel</Nothing>
  return (
    <ul aria-label="合条件的 Kernel" className="divide-y">
      {answer.candidates.map((candidate) => {
        const carrier = carrierOf(candidate.id, chosen)
        return (
          <Line
            key={candidate.id}
            candidate={candidate}
            carrier={carrier}
            checked={carrier !== undefined || chosen.includes(candidate)}
            outcome={outcomes.get(carrier ?? candidate.id)}
            locked={locked}
            onCheck={(checked) => onSkip(candidate.id, !checked)}
          />
        )
      })}
    </ul>
  )
}

function summary(chosen: readonly Candidate[], outcomes: Outcomes): string {
  const refused = chosen.filter(({ id }) => outcomes.get(id) !== null)
  const gone = chosen
    .filter((each) => !refused.includes(each))
    .reduce((sum, { along }) => sum + 1 + along.length, 0)
  return [gone > 0 && `回收了 ${gone} 台`, refused.length > 0 && `${refused.length} 台没有收`]
    .filter(Boolean)
    .join('，')
}

type Step = 'choosing' | 'recycling' | 'done'

function Body({
  rows,
  step,
  onStep,
}: {
  rows: BoardRows
  step: Step
  onStep: (step: Step) => void
}) {
  const [condition, setCondition] = useState(HALF_HOUR)
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set())
  const { outcomes, recycle } = useRecycling()
  const answer = useCandidates(condition, rows)
  const candidates = answer !== null && 'candidates' in answer ? answer.candidates : []
  const kept = candidates.filter(({ id }) => !skipped.has(id))
  // 父 kernel 勾着时孩子随它走，不再单独收。
  const chosen = kept.filter(({ id }) => carrierOf(id, kept) === undefined)
  const going = new Set(chosen.flatMap(({ id, along }) => [id, ...along]))
  const skip = (id: string, skipping: boolean) => {
    const next = new Set(skipped)
    if (skipping) next.add(id)
    else next.delete(id)
    setSkipped(next)
  }
  return (
    <>
      <fieldset disabled={step !== 'choosing'} className="min-w-0">
        <legend className="sr-only">条件</legend>
        <Conditions condition={condition} onChange={setCondition} />
      </fieldset>
      {/* 高度定死：条件一改名单就变长变短，按钮不跟着挪。 */}
      <div className="h-[min(18rem,40svh)] overflow-y-auto rounded-lg border">
        {isTimeless(condition) ? (
          <Nothing>至少写一个时间，不然刚新建的也算闲着</Nothing>
        ) : (
          <Lines
            answer={answer}
            chosen={chosen}
            outcomes={outcomes}
            locked={step !== 'choosing'}
            onSkip={skip}
          />
        )}
      </div>
      <DialogFooter className="sm:items-center">
        {/* 没有收的那一行也许滚在框外面，收完先在这里说。 */}
        <output className="mr-auto text-sm tabular-nums">
          {step === 'done' && summary(chosen, outcomes)}
        </output>
        {step === 'done' ? (
          <DialogClose render={<Button variant="outline" />}>关闭</DialogClose>
        ) : (
          <>
            <DialogClose render={<Button variant="outline" />} disabled={step === 'recycling'}>
              取消
            </DialogClose>
            <Button
              variant="destructive"
              className="min-w-28 tabular-nums"
              disabled={going.size === 0 || step === 'recycling'}
              onClick={() => {
                onStep('recycling')
                void recycle(chosen).then(() => onStep('done'))
              }}
            >
              {step === 'recycling'
                ? '正在回收…'
                : going.size === 0
                  ? '回收'
                  : `回收 ${going.size} 台`}
            </Button>
          </>
        )}
      </DialogFooter>
    </>
  )
}

export function Tidy({ rows }: { rows: BoardRows | undefined }) {
  const [open, setOpen] = useState(false)
  const [step, setStep] = useState<Step>('choosing')
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // 收到一半时不关：还没收的几台有没有收，要在这里说。
        if (step === 'recycling') return
        if (next) setStep('choosing')
        setOpen(next)
      }}
    >
      {/* 名单要照看板写出描述与子 kernel，看板到了才打得开。 */}
      <DialogTrigger render={<Button variant="outline" size="sm" disabled={rows === undefined} />}>
        <BrushCleaning data-icon="inline-start" />
        <span className="max-sm:sr-only">清理闲置</span>
      </DialogTrigger>
      <DialogContent
        showCloseButton={false}
        className="max-h-[calc(100svh-2rem)] overflow-y-auto sm:max-w-2xl"
      >
        <DialogHeader>
          <DialogTitle>清理闲置</DialogTitle>
          <DialogDescription>
            勾着的一起回收：进程停下，变量、格子与它们起的进程都没有了，撤不回来。
          </DialogDescription>
        </DialogHeader>
        {rows !== undefined && <Body rows={rows} step={step} onStep={setStep} />}
      </DialogContent>
    </Dialog>
  )
}
