/* 一个 kernel 的监视：每个名字一个槽，各自的状态与原文。 */
import type { FieldView } from '@hypermorph/view'

import { Terminal } from '@/components/live/ansi'
import { Following } from '@/components/live/shape-value'

import type { Watch } from './kernel'
import { memberOf, said } from './view'

export function WatchList({ field }: { field: FieldView | undefined }) {
  const watches = Object.entries((field?.value ?? {}) as unknown as Record<string, Watch>)
  if (field === undefined || watches.length === 0) return null
  const status = memberOf(field.shape, 'status')
  return (
    <section aria-label={field.title ?? field.name} className="space-y-3">
      <h3 className="text-muted-foreground text-sm">{field.title ?? field.name}</h3>
      {watches.map(([name, watch]) => (
        <div key={name} className="space-y-1">
          <p className="flex flex-wrap items-baseline gap-x-3 font-mono text-sm">
            <span className="font-semibold">{name}</span>
            <span>{said(status, watch.status)}</span>
            {watch.ticket === null ? null : (
              <span className="text-muted-foreground">{watch.ticket} 登记</span>
            )}
          </p>
          {watch.error === null ? null : (
            <p className="text-destructive font-mono text-sm">{watch.error}</p>
          )}
          {watch.output === '' ? null : (
            <Following label={`监视 ${name} 的输出`}>
              <Terminal text={watch.output} framed={false} />
            </Following>
          )}
        </div>
      ))}
    </section>
  )
}
