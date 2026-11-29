/*
 * Agent 视角：交一格并等，原样显示门交回的那一页（与 Agent 逐字相同，交付规则由 Python 画）；
 * 它下面并排是这一格的原文，省略了什么、提示语怎么写，一行行对照
 * （docs/explanation/design.rst 的“Agent 那扇门与自己的页面”）。
 *
 * 输入占满整行、对照放在它下面：要对照的两样东西必须同一条水平线起、一样高，否则「并排对照」
 * 只是两个框放在同一屏里。输入不参与这个对照——它要的是行宽，832 读代码比 404 舒服得多。
 */
import { Button } from '@/components/ui/button'

import { type Answer, type Door, useDoor } from '@/biz/door'
import { useKernelNames } from '@/biz/kernel-names'
import { Original } from '@/biz/original'
import { PageBody, PageHeader } from '@/shell/page-chrome'

import { Compose } from './compose'
import { KERNEL_DRAFT, SOURCE_DRAFT, useDraft } from './draft'

/*
  为什么醒：门写在响应头上——正文里读不出它，而读的人下一步做什么正取决于它。只有闹钟先响的那两种能接着等：
  等到了就是这页要的，kernel 被回收了没有可等的东西。
*/
const WHY_WOKE: Record<string, string> = {
  timeout: '到点了还没结束',
  quiet: '静默了，提前回来',
  ended: 'kernel 被回收',
}

/** 能“接着等”的只有闹钟先响的那两种。 */
const RESUMMABLE = new Set(['timeout', 'quiet'])

interface Keep {
  busy: boolean
  run: () => void
}

/** 头里跟着说的那半句：没收到回答、HTTP 出错，或为什么醒；正常结束时什么都没有。 */
function noteOf(answer: Answer | null): string {
  if (answer === null) return ''
  if (answer.status === 0) return '没有回答'
  if (answer.status !== 200) return `HTTP ${answer.status}`
  return WHY_WOKE[answer.reason ?? ''] ?? ''
}

/** 能接着等的那一页：闹钟先响（timeout、quiet）才有可等的。 */
function keepOf(answer: Answer | null, kernel: string | null, door: Door): Keep | null {
  if (kernel === null || answer === null || answer.status !== 200) return null
  if (!RESUMMABLE.has(answer.reason ?? '')) return null
  return { busy: door.waiting !== null, run: () => door.resume(kernel) }
}

/** 选中的那个还在目录里就用它，否则第一个；一个都没有时 null。 */
function pick(names: readonly string[], chosen: string | null): string | null {
  return chosen !== null && names.includes(chosen) ? chosen : (names[0] ?? null)
}

/*
  答案属于交给它的那个 kernel。换一个 kernel 以后，左边那一页画的是上一个 kernel 的格子，右边那一栏还会拿新 kernel 的
  历史去查同一个票号——两个 kernel 都有一格 cell-1，于是拿别人的格子冒充这一格；“接着等”也会拿新 kernel 去等。
  所以换选择就等于重新开始：左边回到空状态，右边回到此刻那一格。
*/
function answerOf(answer: Answer | null, kernel: string | null): Answer | null {
  return answer !== null && answer.kernel === kernel ? answer : null
}

function WhatAgentReads({ answer, keep }: { answer: Answer | null; keep: Keep | null }) {
  /*
    空状态与有内容时是同一个骨架：区域名、标题、正文。左边这栏在两种状态下都叫「Agent 读到的那一页」，
    读者与读屏都念得出它是什么；换成一个裸 <p> 时，它和对面的「原文」不再同构——并排看过去，
    左边第一行是正文、右边第一行是标题，top 与高度对齐了，内部却对不上。
  */
  const failed = answer !== null && answer.status !== 200
  const note = noteOf(answer)
  return (
    <section aria-label="Agent 读到的那一页" className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-muted-foreground text-sm">
          Agent 读到的那一页
          {note === '' ? '' : ` · ${note}`}
        </h2>
        {keep === null ? null : (
          <Button variant="ghost" size="sm" disabled={keep.busy} onClick={keep.run}>
            {keep.busy ? '在等它跑完…' : '接着等'}
          </Button>
        )}
      </div>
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
  const kernel = pick(names, chosen)
  const answer = answerOf(door.answer, kernel)
  const keep = keepOf(answer, kernel, door)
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
            <WhatAgentReads answer={answer} keep={keep} />
          </div>
          <div className="min-w-0 [&>*]:h-full">
            {kernel === null ? null : (
              <Original
                name={kernel}
                route={answer?.route ?? null}
                slot={answer?.slot ?? null}
                ticket={answer?.ticket ?? null}
              />
            )}
          </div>
        </div>
      </PageBody>
    </>
  )
}
