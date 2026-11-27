/* 一格或一眼的原文：kernel 对象上整段的那一份，给并排对照醒来那一页省略了什么。 */
import { Terminal } from '@/components/live/ansi'
import { Following } from '@/components/live/shape-value'
import { useLive } from '@/components/live/use-live'

import type { Cell } from './kernel'
import { fieldOf } from './view'

/** 行数照 Python 的 splitlines：末尾的换行不多算一行。 */
function lineCount(text: string): number {
  if (text === '') return 0
  return text.split('\n').length - (text.endsWith('\n') ? 1 : 0)
}

function Empty({ slot }: { slot: Cell | null }) {
  return (
    <p className="text-muted-foreground text-sm">
      {slot ? '这一格没有输出。' : '这个 kernel 还没有交过。'}
    </p>
  )
}

export function Original({ name, glance }: { name: string; glance: boolean }) {
  const live = useLive(name)
  const slot = (fieldOf(live.view, glance ? 'glance' : 'cell')?.value ?? null) as Cell | null
  const output = fieldOf(live.view, glance ? 'glance_output' : 'output')?.value
  const text = typeof output === 'string' ? output : ''
  return (
    <section aria-label="原文" className="space-y-2">
      <h2 className="text-muted-foreground flex flex-wrap gap-x-3 text-sm">
        <span>原文</span>
        {slot ? <span className="font-mono">{slot.ticket}</span> : null}
        <span>
          {lineCount(text)} 行，{text.length} 字
        </span>
      </h2>
      {text === '' ? (
        <Empty slot={slot} />
      ) : (
        <Following label="原文的输出">
          <Terminal text={text} framed={false} />
        </Following>
      )}
    </section>
  )
}
