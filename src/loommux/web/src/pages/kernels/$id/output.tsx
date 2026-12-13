/*
 * 一格的输出，两种看法：原文照程序自己的颜色画，Agent 读到的照门交回的几块画（docs/explanation/pages.rst）。框的大小由外面定，
 * 这里只管在框里滚。
 */
import { type ReactNode, useState } from 'react'

import { LogView } from '@/biz/log-view'
import { Parts } from '@/biz/parts'
import { cut, type Segment, terminal } from '@/biz/segments'
import { lines } from '@/biz/lines'
import { Button } from '@/components/ui/button'

import type { AgentPage } from './use-agent-page'

/** 一次画多少行：几万行一起排版，滚动会卡。 */
const CHUNK = 2000

/** 占满框里余下的高；上下排时框照内容长，给它一个自己的最大高度。 */
const FRAME = 'flex-1 group-data-[compare=stacked]/compare:max-h-[60svh]'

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
      className={`min-h-0 overflow-y-auto px-3 py-2 focus-visible:outline-offset-[-2px] ${FRAME}`}
    >
      {children}
    </section>
  )
}

/** 还在长的：打开就在最新的几行，跟着走。从哪一行画起打开时定下，以后只往前挪。 */
function Growing({ parts }: { parts: readonly Segment[] }) {
  const [start, setStart] = useState(() => Math.max(0, lines(terminal(parts)).length - CHUNK))
  return (
    <LogView
      label="原文"
      earlier={{ count: start, onShow: () => setStart(Math.max(0, start - CHUNK)) }}
      className={FRAME}
    >
      <Parts parts={start === 0 ? parts : cut(parts, start)[1]} />
    </LogView>
  )
}

/** 写完了的：从第一行读起，很长的往后一段段画。 */
function Written({ parts }: { parts: readonly Segment[] }) {
  const [end, setEnd] = useState(CHUNK)
  const [shown, rest] = cut(parts, end)
  const left = lines(terminal(rest)).length
  return (
    <Still label="原文">
      <Parts parts={shown} />
      {left > 0 && (
        <Button
          variant="ghost"
          size="sm"
          className="mt-1 -ml-2"
          onClick={() => setEnd(end + CHUNK)}
        >
          {`后面还有 ${left.toLocaleString('zh-CN')} 行`}
        </Button>
      )}
    </Still>
  )
}

/** 一串分段的原文。打开时还在跑的一直照还在长的画：跑完的那一刻换成另一种，读到哪里就丢了。 */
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
  if (parts.length === 0) return <Note>{empty}</Note>
  return growing ? <Growing parts={parts} /> : <Written parts={parts} />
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
