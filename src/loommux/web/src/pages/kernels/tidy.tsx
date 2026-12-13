/*
 * 清理闲置（docs/explanation/pages.rst 的“Kernel 列表”）：上面写条件，下面当场列出合条件的各台，勾着的一起回收。收完以后
 * 名单还在，每一行写着收了没有：收掉的是最后一台，表空了，结果也看得见。
 */
import { BrushCleaning } from 'lucide-react'
import { type ReactNode, useState } from 'react'

import type { BoardRows } from '@/biz/board'
import { Choice } from '@/biz/choice'
import { carrierOf } from '@/biz/group'
import { type Condition, isTimeless, RUNNING } from '@/biz/idle'
import { Minutes } from '@/biz/minutes'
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

import { CandidateItem } from './candidate-item'
import { type Candidate, countOf, type Outcomes, useRecycling } from './use-recycling'
import { useCandidates } from './use-tidy'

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
  const ids = chosen.map(({ id }) => id)
  return (
    <ul aria-label="合条件的 Kernel" className="divide-y">
      {answer.candidates.map((candidate) => {
        const { id, row } = candidate
        const carrier = carrierOf(id, ids)
        return (
          <CandidateItem
            key={id}
            candidate={candidate}
            carrier={carrier}
            outcome={outcomes.get(carrier ?? id)}
          >
            <Checkbox
              className="mt-1"
              aria-label={`${id} ${row?.description ?? ''}`}
              checked={carrier !== undefined || chosen.includes(candidate)}
              disabled={locked || carrier !== undefined}
              onCheckedChange={(checked) => onSkip(id, !checked)}
            />
          </CandidateItem>
        )
      })}
    </ul>
  )
}

function summary(chosen: readonly Candidate[], outcomes: Outcomes): string {
  const refused = chosen.filter(({ id }) => outcomes.get(id) !== null)
  const gone = countOf(chosen.filter((each) => !refused.includes(each)))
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
  const keptIds = kept.map(({ id }) => id)
  // 父 kernel 勾着时孩子随它走，不再单独收。
  const chosen = kept.filter(({ id }) => carrierOf(id, keptIds) === undefined)
  const going = countOf(chosen)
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
              disabled={going === 0 || step === 'recycling'}
              onClick={() => {
                onStep('recycling')
                void recycle(chosen).then(() => onStep('done'))
              }}
            >
              {step === 'recycling' ? '正在回收…' : going === 0 ? '回收' : `回收 ${going} 台`}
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
