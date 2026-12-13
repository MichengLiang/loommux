/*
 * 自动回收：daemon 对象的 recycle_when，每组至多一个条件（docs/explanation/recycling.rst 的“最后操作与回收”）。一组一行，
 * 时间都空着就是不自动收：没有时间的条件守护者也不存。
 */
import { invokeCommand } from '@hypermorph/state'
import { type ReactNode, useState } from 'react'

import { type Condition, type Group, isTimeless, RUNNING } from '@/biz/idle'
import { Minutes } from '@/biz/minutes'
import { fieldOf } from '@/biz/view'
import { commandFailure, useLive } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import { Skeleton } from '@/components/ui/skeleton'
import { commitOnEnter } from '@/pages/settings/commit-on-enter'
import { Row } from '@/pages/settings/row'
import { Segmented } from '@/pages/settings/segmented'

type Policy = Partial<Record<Group, Condition>>

const NAMES: Record<Group, string> = { declared: '有过会话的', undeclared: '没有会话的' }

const OFF: Condition = { idle_minutes: null, away_minutes: null, running: 'exclude' }

const TREATED: Record<Condition['running'], string> = {
  exclude: '在跑的不收',
  include: '在跑的也收',
  only: '只收在跑的',
}

/** 这一组此刻会怎样，说成一句话。 */
function sentence(condition: Condition): string {
  if (isTimeless(condition)) return '现在不自动回收，写上时间就开始'
  const times = [
    condition.away_minutes !== null && `会话断开超过 ${condition.away_minutes} 分钟`,
    condition.idle_minutes !== null && `最后操作超过 ${condition.idle_minutes} 分钟`,
  ].filter(Boolean)
  return `${times.join('，而且')}，就回收；${TREATED[condition.running]}`
}

/** 改了立即存。存下的那一份到之前先画改成的样子；没有存下就翻回来，说出为什么。 */
function useRule(group: Group, stored: Condition | undefined) {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [draft, setDraft] = useState<{ over: Condition | undefined; to: Condition } | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const condition = draft !== null && draft.over === stored ? draft.to : (stored ?? OFF)
  const set = async (change: Partial<Condition>) => {
    const to = { ...condition, ...change }
    setDraft({ over: stored, to })
    setProblem(null)
    const off = isTimeless(to)
    // 本来就关着，时间也还没写：没有东西可存，先记着在跑的怎样对待。
    if (off && stored === undefined) return
    try {
      await invokeCommand(
        'daemon',
        'set_recycle_when',
        off ? { group } : { group, condition: { ...to } },
        { caller, baseUrl },
      )
    } catch (error) {
      setDraft(null)
      setProblem(commandFailure(error).message)
    }
  }
  return { condition, set, problem }
}

function Part({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className="text-muted-foreground text-sm">{label}</span>
      {children}
    </div>
  )
}

function Rule({ group, stored }: { group: Group; stored: Condition | undefined }) {
  const { condition, set, problem } = useRule(group, stored)
  const name = NAMES[group]
  const time = (key: 'idle_minutes' | 'away_minutes', label: string) => (
    <Part label={label}>
      <Minutes
        label={`${name}：${label}`}
        value={condition[key]}
        onValueCommitted={(minutes) => minutes !== condition[key] && void set({ [key]: minutes })}
        onKeyDown={commitOnEnter}
      />
    </Part>
  )
  return (
    <Row label={name} desc={sentence(condition)} problem={problem}>
      <div className="grid gap-3">
        {group === 'declared' && time('away_minutes', '会话断开超过')}
        {time('idle_minutes', '最后操作超过')}
        <Part label="在跑的">
          <Segmented
            name={`${name}：在跑的`}
            options={RUNNING.map(([value, label]) => ({ value, label }))}
            value={condition.running}
            onChange={(running) => void set({ running })}
          />
        </Part>
      </div>
    </Row>
  )
}

export default function Rows() {
  const policy = fieldOf(useLive('daemon').view, 'recycle_when')?.value as unknown as
    | Policy
    | undefined
  if (policy === undefined) return <Skeleton className="my-5 h-64 rounded-lg" />
  return (
    <>
      <Rule group="declared" stored={policy.declared} />
      <Rule group="undeclared" stored={policy.undeclared} />
      <p className="text-muted-foreground py-5 text-sm">
        这里改的只管到守护者重启。要长久，写进配置目录 config.py 的 recycle_when。
      </p>
    </>
  )
}
