/*
 * 自动回收：daemon 对象的 recycle_when，存下来的筛选（docs/explanation/design.rst 的“最后操作与回收”）。读的是活对象；存一个
 * 筛选在看板上方的筛选栏（“设为自动回收”），这里说存的是哪一个，并能关掉。
 */
import { invokeCommand } from '@hypermorph/state'
import { useState } from 'react'

import { commandFailure, useLive } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import { Button } from '@/components/ui/button'

import type { Condition, Running } from './recycle-bar'
import { fieldOf } from './view'

const TREATED: Record<Running, string> = {
  exclude: '在跑的不收',
  include: '在跑的也收',
  only: '只收在跑的',
}

export function RecyclingPolicy() {
  const live = useLive('daemon')
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const [failure, setFailure] = useState<string | null>(null)
  const field = fieldOf(live.view, 'recycle_when')
  if (field === undefined) return null
  const condition = field.value as unknown as Condition | null
  const off = async () => {
    try {
      await invokeCommand('daemon', 'set_recycle_when', {}, { caller, baseUrl })
      setFailure(null)
    } catch (error) {
      setFailure(commandFailure(error).message)
    }
  }
  return (
    <section aria-label="自动回收" className="flex flex-wrap items-start justify-between gap-3">
      <div className="space-y-1">
        <h2 className="text-muted-foreground text-sm">自动回收</h2>
        <p className="text-sm">
          {condition === null
            ? '关：只在有人按下回收时收；看板上方的筛选可以“设为自动回收”'
            : `最后操作超过 ${condition.idle_minutes} 分钟的 kernel 由守护者收掉，${TREATED[condition.running]}`}
        </p>
        {failure === null ? null : <p className="text-destructive text-sm">{failure}</p>}
      </div>
      {condition === null ? null : (
        <Button variant="outline" onClick={() => void off()}>
          关掉自动回收
        </Button>
      )}
    </section>
  )
}
