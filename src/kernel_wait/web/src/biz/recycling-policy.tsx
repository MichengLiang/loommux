/*
 * 自动回收：daemon 对象的 recycle_after（docs/explanation/design.rst 的“最后操作与回收”）。读的是活对象，设定用 SDK 的
 * 命令控件，表单与检查器同一份规则。
 */
import { useLive } from '@/components/live/use-live'

import { Commands } from './commands'
import { fieldOf } from './view'

export function RecyclingPolicy() {
  const live = useLive('daemon')
  const field = fieldOf(live.view, 'recycle_after')
  if (field === undefined) return null
  const minutes = field.value
  return (
    <section aria-label="自动回收" className="flex flex-wrap items-start justify-between gap-3">
      <div className="space-y-1">
        <h2 className="text-muted-foreground text-sm">自动回收</h2>
        <p className="text-sm">
          {typeof minutes === 'number'
            ? `最后操作超过 ${minutes} 分钟、又不在跑的 kernel，由守护者收掉`
            : '关：只在有人按下回收时收'}
        </p>
      </div>
      <Commands live={live} names={['set_recycle_after']} />
    </section>
  )
}
