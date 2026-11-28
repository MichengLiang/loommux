/*
 * Agent 视角：交一格并等，原样显示门交回的那一页（与 Agent 逐字相同，交付规则由 Python 画）；旁边是这一格的原文，
 * 省略了什么、提示语怎么写，并排对照（docs/explanation/design.rst 的“Agent 那扇门与自己的页面”）。
 */
import { useDoor, type Answer } from '@/biz/door'
import { useKernelNames } from '@/biz/kernel-names'
import { Original } from '@/biz/original'
import { PageBody, PageHeader } from '@/shell/page-chrome'

import { Compose } from './compose'
import { KERNEL_DRAFT, SOURCE_DRAFT, useDraft } from './draft'

function WhatAgentReads({ answer }: { answer: Answer | null }) {
  if (answer === null) {
    return (
      <p className="text-muted-foreground text-sm">
        交一格以后，Agent 读到的那一页出现在这里，一个字不改。
      </p>
    )
  }
  const failed = answer.status !== 200
  return (
    <section aria-label="Agent 读到的那一页" className="space-y-2">
      <h2 className="text-muted-foreground text-sm">
        Agent 读到的那一页
        {failed ? ` · ${answer.status === 0 ? '没有回答' : `HTTP ${answer.status}`}` : ''}
      </h2>
      <pre
        aria-label="那一页的正文"
        className={`bg-muted w-full rounded-md p-3 font-mono text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere${failed ? ' text-destructive' : ''}`}
      >
        {answer.text}
      </pre>
    </section>
  )
}

export default function Page() {
  const names = useKernelNames() ?? []
  const [chosen, setChosen] = useDraft<string | null>(KERNEL_DRAFT, null)
  const [source, setSource] = useDraft(SOURCE_DRAFT, '')
  const door = useDoor()
  const kernel = chosen !== null && names.includes(chosen) ? chosen : (names[0] ?? null)
  return (
    <>
      <PageHeader />
      <PageBody className="grid gap-8 xl:grid-cols-2">
        <div className="min-w-0 space-y-6">
          {names.length === 0 ? (
            <p className="text-muted-foreground text-sm">
              还没有 kernel：先在“kernel 们”里申请一个。
            </p>
          ) : (
            <Compose
              names={names}
              kernel={kernel}
              onKernel={setChosen}
              source={source}
              onSource={setSource}
              door={door}
            />
          )}
          <WhatAgentReads answer={door.answer} />
        </div>
        <div className="min-w-0">
          {kernel === null ? null : (
            <Original name={kernel} glance={door.answer?.slot === 'look'} />
          )}
        </div>
      </PageBody>
    </>
  )
}
