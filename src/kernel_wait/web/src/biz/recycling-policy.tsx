/*
 * 自动回收：daemon 对象的 recycle_when，每组至多一条存下来的筛选（docs/explanation/recycling.rst 的“最后操作与回收”与“在场”的
 * “策略按组”）。读的是活对象；存一条在看板那一组的筛选栏（“设为自动回收”），这里说每组存的是哪一条，并能各自关掉。
 */
import { invokeCommand } from '@hypermorph/state'
import { useState } from 'react'

import { commandFailure, useLive } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import { Button } from '@/components/ui/button'

import type { Condition, Group, Running } from './recycle-bar'
import { fieldOf } from './view'

const TREATED: Record<Running, string> = {
  exclude: '在跑的不收',
  include: '在跑的也收',
  only: '只收在跑的',
}

const NAMED: Record<Group, string> = { declared: '有声明的一组', undeclared: '没声明的一组' }

/** 一条存下的筛选说成一句话：写了的几项时间都要到（“且”），在跑的怎样对待。 */
function sentence(condition: Condition): string {
  const times = [
    condition.away_minutes === null ? null : `离开超过 ${condition.away_minutes} 分钟`,
    condition.idle_minutes === null ? null : `最后操作超过 ${condition.idle_minutes} 分钟`,
  ].filter((part) => part !== null)
  return `${times.join('且')}的 kernel 由守护者收掉，${TREATED[condition.running]}`
}

export function RecyclingPolicy() {
  const live = useLive('daemon')
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [failure, setFailure] = useState<string | null>(null)
  const field = fieldOf(live.view, 'recycle_when')
  if (field === undefined) return null
  const policy = field.value as unknown as Partial<Record<Group, Condition>>
  const rules = (['declared', 'undeclared'] as const).flatMap((group) => {
    const condition = policy[group]
    return condition === undefined ? [] : [[group, condition] as const]
  })
  const off = async (group: Group) => {
    try {
      await invokeCommand('daemon', 'set_recycle_when', { group }, { caller, baseUrl })
      setFailure(null)
    } catch (error) {
      setFailure(commandFailure(error).message)
    }
  }
  return (
    <section aria-label="自动回收" className="space-y-1">
      <h2 className="text-muted-foreground text-sm">自动回收</h2>
      {rules.length === 0 ? (
        <p className="text-sm">关：只在有人按下回收时收；看板里每一组的筛选都可以“设为自动回收”</p>
      ) : (
        <ul className="space-y-1">
          {rules.map(([group, condition]) => (
            <li key={group} className="flex flex-wrap items-center justify-between gap-3 text-sm">
              <span>
                {NAMED[group]}：{sentence(condition)}
              </span>
              <Button
                variant="outline"
                size="sm"
                aria-label={`关掉${NAMED[group]}的自动回收`}
                onClick={() => void off(group)}
              >
                关掉
              </Button>
            </li>
          ))}
        </ul>
      )}
      {failure === null ? null : <p className="text-destructive text-sm">{failure}</p>}
    </section>
  )
}
