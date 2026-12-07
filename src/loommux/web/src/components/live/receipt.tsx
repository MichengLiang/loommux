import type { Shape } from '@hypermorph/view'
import { createContext, type ReactNode, useContext } from 'react'
import { Peek } from './shape-value'
import type { Outcome } from './use-live'

/*
 * 回执：面板底部预留的一行，写着最近一次调用与它交回的值，或被拒的原因（docs/explanation/matching/defaults.rst 的
 * “按的默认”）。命令的返回值是一个值，照它的形状经 <Value> 画；被拒的原因也落在这里，不插在按钮下面——
 * 插进去的那一行会把下面的控件推开，手刚按过的地方就不在原处了。
 *
 * 这一行一直在，没有调用过时也占着同样的高度，所以它出现内容时别的控件不动。只放一行：交回的值画在一扇一行高的窗
 * 里（shape-value.tsx 的 Peek），放不下时点开看全；长的原因截断，全文在悬停与读屏处。
 *
 * 命令画在字段那一行与命令条里，回执在面板底部，所以记下这一次调用的是一个 context：LiveObjectView 提供它。
 * 应用把 CommandControl 单独放在别处（手表上的两个按钮）时没有回执，被拒的原因照旧写在按钮旁边。
 */

export interface Call {
  /** 按钮上的名字。 */
  label: string
  outcome: Outcome
  /** 命令返回值的形状（视图模型的 command.result）。 */
  result: Shape
}

const ReceiptContext = createContext<((call: Call) => void) | null>(null)

export function ReceiptProvider({ record, children }: { record: (call: Call) => void; children: ReactNode }) {
  return <ReceiptContext value={record}>{children}</ReceiptContext>
}

/** 记下一次调用的函数；不在 LiveObjectView 里（没有回执行）时是 null。 */
export function useReceipt(): ((call: Call) => void) | null {
  return useContext(ReceiptContext)
}

export function Receipt({ call }: { call: Call | null }) {
  return (
    <div data-receipt className="flex min-h-6 min-w-0 items-center gap-2 text-sm" aria-live="polite">
      {call !== null && (
        <>
          <span className="shrink-0 text-muted-foreground">{call.label}</span>
          {call.outcome.ok ? (
            call.outcome.value === null || call.outcome.value === undefined ? (
              // 没有交回值的命令（Python 的 None）：这一次成了，就照实说成了。
              <span>完成</span>
            ) : (
              <span className="min-w-0">
                <Peek shape={call.result} value={call.outcome.value} lines={1} />
              </span>
            )
          ) : (
            <span role="alert" title={call.outcome.message} className="min-w-0 truncate text-destructive">
              {call.outcome.message}
            </span>
          )}
        </>
      )}
    </div>
  )
}
