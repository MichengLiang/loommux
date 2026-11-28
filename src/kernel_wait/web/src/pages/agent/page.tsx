/*
 * Agent 视角：交一格并等，原样显示门交回的那一页（与 Agent 逐字相同，交付规则由 Python 画）；
 * 它下面并排是这一格的原文，省略了什么、提示语怎么写，一行行对照
 * （docs/explanation/design.rst 的“Agent 那扇门与自己的页面”）。
 *
 * 输入占满整行、对照放在它下面：要对照的两样东西必须同一条水平线起、一样高，否则「并排对照」
 * 只是两个框放在同一屏里。输入不参与这个对照——它要的是行宽，832 读代码比 404 舒服得多。
 */
import { useDoor, type Answer } from '@/biz/door'
import { useKernelNames } from '@/biz/kernel-names'
import { Original } from '@/biz/original'
import { PageBody, PageHeader } from '@/shell/page-chrome'

import { Compose } from './compose'
import { KERNEL_DRAFT, SOURCE_DRAFT, useDraft } from './draft'

function WhatAgentReads({ answer }: { answer: Answer | null }) {
  /*
    空状态与有内容时是同一个骨架：区域名、标题、正文。左边这栏在两种状态下都叫「Agent 读到的那一页」，
    读者与读屏都念得出它是什么；换成一个裸 <p> 时，它和对面的「原文」不再同构——并排看过去，
    左边第一行是正文、右边第一行是标题，top 与高度对齐了，内部却对不上。
  */
  const failed = answer !== null && answer.status !== 200
  const why = answer === null ? '' : answer.status === 0 ? '没有回答' : `HTTP ${answer.status}`
  return (
    <section aria-label="Agent 读到的那一页" className="space-y-2">
      <h2 className="text-muted-foreground text-sm">
        Agent 读到的那一页
        {failed ? ` · ${why}` : ''}
      </h2>
      {answer === null ? (
        <p className="text-muted-foreground text-sm">
          Agent 原样收到的那一页会出现在这里；和对面那一格的原文对着看，省略了什么一眼能看出来。
        </p>
      ) : (
        <pre
          aria-label="那一页的正文"
          className={`bg-muted w-full rounded-md p-3 font-mono text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere${failed ? ' text-destructive' : ''}`}
        >
          {answer.text}
        </pre>
      )}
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
      <PageBody className="space-y-6">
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
        {/* 两块都撑满这一行的高度，对照才从同一条线起、在同一条线收。 */}
        <div className="grid gap-6 xl:grid-cols-2">
          <div className="min-w-0 [&>*]:h-full">
            <WhatAgentReads answer={door.answer} />
          </div>
          <div className="min-w-0 [&>*]:h-full">
            {kernel === null ? null : (
              <Original name={kernel} glance={door.answer?.slot === 'look'} />
            )}
          </div>
        </div>
      </PageBody>
    </>
  )
}
