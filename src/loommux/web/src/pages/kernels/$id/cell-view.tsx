/* 一格：第一行是它的号、成没成、跑了多久，下面代码与输出对着看。最近一眼也是这个样子，只是没有号。 */
import { type ReactNode, useEffect, useMemo, useState } from 'react'

import { lines } from '@/biz/lines'
import { terminal } from '@/biz/segments'
import { Button } from '@/components/ui/button'
import { Compare } from '@/shell/split'

import { Card } from './card'
import { Code } from './code'
import { AgentRead, Original } from './output'
import { StatusMark } from './status-mark'
import { Took } from './took'
import type { AgentPage } from './use-agent-page'
import { isRunning, type Shown } from './use-kernel'

function Copy({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(false), 2000)
    return () => clearTimeout(timer)
  }, [copied])
  // 浏览器只在安全的来源（https 与本机）给剪贴板；局域网里用 http 打开时没有它。
  if (!('clipboard' in navigator)) return null
  return (
    <Button
      variant="ghost"
      size="sm"
      className="w-16"
      onClick={() => void navigator.clipboard.writeText(text).then(() => setCopied(true))}
    >
      {copied ? '已复制' : '复制'}
    </Button>
  )
}

/** 一个字都没有，是哪一种没有。 */
function emptyOf({ ticket, status, output }: Shown): string {
  if (ticket === null) return '在另一格里执行的，它的输出在那一格里'
  if (isRunning(status)) return '还没有写出内容'
  if (status === 'lost') return '没有输出：进程死在这一格'
  return output === null ? '历史里还没有写下这一格的输出' : '没有输出'
}

/** 输出那一栏名字后面的一句：写完了的有多少行；Agent 读到的是提示语时，说它被省略了。 */
function useNote(cell: Shown, page: AgentPage | null): string | null {
  const { output, status } = cell
  const count = useMemo(
    () => (isRunning(status) || output === null ? null : lines(terminal(output)).length),
    [status, output],
  )
  if (page !== null) return page.kind === 'page' && page.omitted ? '太长，已省略' : null
  return count ? `${count.toLocaleString('zh-CN')} 行` : null
}

export function CellView({
  heading,
  cell,
  words,
  page,
  busy = false,
  choice,
}: {
  heading: string
  cell: Shown
  /** 状态的说法。 */
  words: string
  /** 给了就画 Agent 读到的，不给画原文。 */
  page: AgentPage | null
  /** 正在取要换上的那一格；屏幕先不动，只让读屏知道。 */
  busy?: boolean
  /** 换一种看法的控件。 */
  choice?: ReactNode
}) {
  const note = useNote(cell, page)
  return (
    <section
      aria-label={heading}
      aria-busy={busy}
      // 代码与输出上下排时，两块的最大高度照这一格的高分（shares.ts），所以它是一个量得出高的容器；矮得分不下时，
      // 整格在写一格的上面滚，不把它挤下去。
      className="[container-type:size] flex min-h-0 flex-1 flex-col gap-3 has-data-[compare=stacked]:overflow-y-auto"
    >
      <div className="flex h-7 shrink-0 items-center gap-4 text-sm">
        <h2 className="shrink-0 font-mono text-base font-semibold">{heading}</h2>
        <StatusMark status={cell.status} words={words} />
        <span className="text-muted-foreground shrink-0 tabular-nums">
          <Took of={cell} />
        </span>
        {cell.error !== null && (
          <span className="text-destructive-foreground min-w-0 truncate" title={cell.error}>
            {cell.error}
          </span>
        )}
      </div>
      <Compare
        name="cell"
        first={
          <Card title="代码" aside={<Copy text={cell.source} />}>
            <Code text={cell.source} />
          </Card>
        }
        second={
          <Card title="输出" note={note} aside={choice}>
            {page === null ? (
              <Original
                parts={cell.output ?? []}
                running={isRunning(cell.status)}
                empty={emptyOf(cell)}
              />
            ) : (
              <AgentRead page={page} />
            )}
          </Card>
        }
      />
    </section>
  )
}
