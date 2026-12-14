/*
 * 一格的输出，两种看法：原文照程序自己的颜色画，Agent 读到的照门交回的几块画（docs/explanation/pages.rst）。框的大小由外面定，
 * 这里只管在框里滚。
 */
import { type ReactNode, useState } from 'react'

import { LogView } from '@/biz/log-view'
import { RowView } from '@/biz/row-view'
import type { Segment } from '@/biz/segments'
import { useRows } from '@/biz/use-rows'

import { SHARES } from './shares'
import type { AgentPage } from './use-agent-page'

/** 占满框里余下的高；上下排时框照内容长，有自己的最大高度。 */
const FRAME = `flex-1 ${SHARES.output}`

const Note = ({ children }: { children: ReactNode }) => (
  <p className="text-muted-foreground px-3 py-2 text-sm">{children}</p>
)

/** 从第一行读起的一块。里面多半没有可聚焦的东西，不聚焦它，只用键盘的人滚不动。 */
function Still({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 见上。
      tabIndex={0}
      data-slot="log"
      aria-label={label}
      className={`min-h-0 overflow-y-auto px-3 py-2 ${FRAME}`}
    >
      {children}
    </section>
  )
}

/**
 * 一串分段的原文。打开时还在跑的从最新的几行看起、跟着走，写完了的从第一行读起；这件事打开时定下：跑完的那一刻换成另一种，读到哪里
 * 就丢了。
 */
export function Original({
  parts,
  running,
  empty,
}: {
  parts: readonly Segment[]
  running: boolean
  /** 一个字都没有时说什么。 */
  empty: string
}) {
  const [growing] = useState(running)
  const rows = useRows(parts)
  if (parts.length === 0) return <Note>{empty}</Note>
  return (
    <LogView label="原文" count={rows.length} from={growing ? 'end' : 'start'} className={FRAME}>
      {(index) => <RowView row={rows[index]} />}
    </LogView>
  )
}

/** 那一页是等宽的纯文字与图，一个字不改。 */
export function AgentRead({ page }: { page: AgentPage }) {
  if (page.kind === 'failed') return <Note>没有取到：{page.message}</Note>
  return (
    <Still label="Agent 读到的">
      {page.blocks.map((block, index) =>
        'text' in block ? (
          <pre
            key={index}
            className="font-mono text-sm leading-relaxed wrap-anywhere whitespace-pre-wrap"
          >
            {block.text}
          </pre>
        ) : (
          <img
            key={index}
            src={`data:${block.mime};base64,${block.data}`}
            alt={block.alt}
            className="my-2 block h-auto max-w-full"
          />
        ),
      )}
    </Still>
  )
}
