/*
 * 最近一格（或最近一眼）的样子：像 notebook 那样写 In [n]，下面是代码，再下面是原文。原文整段，不按 8,192 token 交付：
 * 人在浏览器里自己会滚（docs/explanation/design.rst 的“Agent 那扇门与自己的页面”），交付规则只在 Agent 那一页上。
 */
import type { FieldView, Shape } from '@hypermorph/view'

import { Terminal } from '@/components/live/ansi'
import { Following } from '@/components/live/shape-value'

import type { Cell } from './kernel'
import { memberOf, said } from './view'

/** 一格的提示符：开始执行以前没有格子号，写空白，像 Jupyter 里排着队的格子；一眼不进历史，没有号。 */
function prompt(cell: Cell, glance: boolean): string {
  if (glance) return '看一眼'
  return `In [${cell.number ?? ' '}]:`
}

function CellHead({ cell, shape, glance }: { cell: Cell; shape: Shape; glance: boolean }) {
  return (
    <h3 className="flex flex-wrap items-baseline gap-x-3 font-mono text-sm">
      <span className="text-primary font-semibold">{prompt(cell, glance)}</span>
      <span className="text-muted-foreground">{cell.ticket}</span>
      <span>{said(memberOf(shape, 'status'), cell.status)}</span>
      {cell.full_output ? <span className="text-muted-foreground">完整输出</span> : null}
    </h3>
  )
}

function Output({ field }: { field: FieldView | undefined }) {
  const text = typeof field?.value === 'string' ? field.value : ''
  if (text === '') return null
  return (
    <Following label={field?.title ?? '输出'}>
      <Terminal text={text} framed={false} />
    </Following>
  )
}

export function CellBlock({
  slot,
  output,
  glance = false,
}: {
  slot: FieldView | undefined
  output: FieldView | undefined
  glance?: boolean
}) {
  const cell = (slot?.value ?? null) as Cell | null
  if (slot === undefined || cell === null) return null
  return (
    <section aria-label={slot.title ?? slot.name} className="space-y-2">
      <CellHead cell={cell} shape={slot.shape} glance={glance} />
      <pre className="bg-muted/60 w-full rounded-md p-3 font-mono text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere">
        {cell.source}
      </pre>
      {cell.error === null ? null : (
        <p className="text-destructive font-mono text-sm wrap-anywhere">{cell.error}</p>
      )}
      <Output field={output} />
    </section>
  )
}
