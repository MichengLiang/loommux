import type { CommandView, FieldView } from '@hypermorph/view'
import { HardDrive } from 'lucide-react'
import { type ReactNode, useId, useState } from 'react'
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { CommandControl, drawsValue } from './command-control'
import { drawnBy, useMatching, Value } from './matching'
import { type Drawer, lifecycleOf, type Provenance, provenanceOf, spoken } from './provenance'
import { type Call, Receipt, ReceiptProvider } from './receipt'
import { isLong } from './shape-value'
import type { Live, WatchStatus } from './use-live'

/*
 * 一个活对象的默认视图：属性面板。
 *
 * 一个字段一行。短值（真假、选择、数、时刻、单行文字、文件）名字在左、值在右——Blender 的属性编辑器、
 * Unity 的 Inspector 与系统设置里的设置行都这样排，一屏放得下一个对象的全部字段。长值（多行与标了文法的
 * 文字、追加的文字、集合、映射、记录）名字在上、值占满整行：挤在右边那一列里，一行只放得下十几个字，读的人
 * 要来回折返（docs/explanation/matching/defaults.rst 的“行有两种”）。命令按它陈述改动
 * 的字段归位：只改一个字段的命令属于那一行，其中的设值器（由 @hypermorph/view
 * 认出）画在值的位置；同一行的其他命令（开窗、关窗）站在值旁边；改动几个字段
 * 或没有陈述的命令留在底部的命令条。字段被隐藏时，它那一行的命令回到命令条。
 * 命令照声明的顺序排，不随可不可用重排：按钮的位置是手记住的；撤不回来的排在末尾，与其余隔开。
 * 面板最底下是回执（receipt.tsx）：一直占着一行，写着最近一次调用交回的值或被拒的原因。
 *
 * Naked Objects 留下的教训是生成的界面必须能逃出去（见 ui-projection）。
 * ``components`` 按字段或命令的名字替换任意一处，其余部分继续由描述生成；
 * 替换一个字段只换掉值的画法，它的设值器仍站在旁边。``hide`` 让窄屏只留下
 * 需要的几项。一类值（类型的名字、标记、形状词）的画法在应用的表里换（matching.tsx），不在这里。
 *
 * ``provenance`` 让每一行的展签与每条命令在悬停与键盘聚焦时说出来历：声明处关于它说过的话，与它由表里哪一项画出
 * （provenance.ts）。这是说给写代码的人的，检查器打开它；应用的页面默认不开，用的人不需要知道“由 number 画出”。
 */

const STATUS_TEXT: Record<WatchStatus, string> = {
  unwatched: '没有在看',
  connecting: '重新连接中',
  live: '',
  paused: '已暂停更新',
  failed: '状态接不上，等新的基线',
  closed: '已结束',
  absent: '没有打开',
}

export type Part =
  | { field: FieldView; live: Live; command?: never }
  | { command: CommandView; live: Live; field?: never }

export interface LiveObjectViewProps {
  live: Live
  title?: ReactNode
  components?: Record<string, (part: Part) => ReactNode>
  hide?: readonly string[]
  provenance?: boolean
  className?: string
}

export function LiveObjectView({ live, title, components = {}, hide = [], provenance = false, className }: LiveObjectViewProps) {
  const [last, setLast] = useState<Call | null>(null)
  const { values } = useMatching()
  const view = live.view
  // 面板永远不比放它的那一格宽：应用把它放进网格或 flex 时，里面不折行的内容（摘要行很长的命令按钮）不该把那一格撑开；
  // 按钮在面板里截断，宽表格由它自己的滚动区接住。
  const card = className === undefined ? 'min-w-0' : `min-w-0 ${className}`
  if (view === null) {
    // 服务端说这个身份此刻没有打开：没有描述可画，也不再等，所以不报 busy。
    if (live.status === 'absent') {
      return (
        <Card className={card} data-object={live.objectId} data-status="absent">
          <CardHeader>
            <CardTitle>{live.objectId}</CardTitle>
            <CardDescription role="status">{STATUS_TEXT.absent}</CardDescription>
          </CardHeader>
        </Card>
      )
    }
    return (
      <Card className={card} aria-busy="true">
        <CardHeader>
          <CardTitle>正在连接 {live.objectId}</CardTitle>
        </CardHeader>
      </Card>
    )
  }
  const fields = view.fields.filter((field) => !hide.includes(field.name))
  const commands = ordered(view.commands.filter((command) => !hide.includes(command.name)))
  const shown = new Set(fields.map((field) => field.name))
  const rowOf = (command: CommandView) =>
    command.modifies?.length === 1 && shown.has(command.modifies[0]) ? command.modifies[0] : null
  const loose = commands.filter((command) => rowOf(command) === null)
  const settled = loose.filter((command) => !command.irreversible)
  const final = loose.filter((command) => command.irreversible)
  const draw = (command: CommandView, field?: FieldView) => {
    const custom = components[command.name]
    return custom ? (
      <div key={command.name}>{custom({ command, live })}</div>
    ) : (
      <CommandControl key={command.name} command={command} live={live} field={field} provenance={provenance} />
    )
  }
  return (
    <Card className={card} data-object={view.objectId} data-status={live.status}>
      <ReceiptProvider record={setLast}>
      <CardHeader>
        <CardTitle>{title ?? view.description ?? view.name}</CardTitle>
        {live.status !== 'live' && <CardDescription role="status">{STATUS_TEXT[live.status]}</CardDescription>}
      </CardHeader>
      {/*
        行按卡片自己的宽度排版：名字一列 7rem，值一列至少要放下三选一的切换组
        （约 11rem），加上间距约 20rem（@xs）。更窄时名字在上、值在下，切换组
        不会被卡片裁掉。卡片放在多宽的地方由应用决定，所以看容器而不看视口。
      */}
      <CardContent className="@container divide-y">
        {fields.map((field) => {
          const custom = components[field.name]
          const own = commands.filter((command) => rowOf(command) === field.name)
          const setter = own.find((command) => command.name === field.setter)
          // 取值有限的设值器与开关自己就显示当前值；其余设值器是表单，值照常显示。
          const setterIsValue = custom === undefined && setter !== undefined && drawsValue(setter)
          const long = isLong(field.shape)
          const drawer: Drawer = custom !== undefined
            ? { by: 'components', name: field.name }
            : setterIsValue
              ? { by: 'controls', kind: setter.kind, setter: setter.name }
              : { by: 'values', keys: drawnBy(field.shape, values) }
          return (
            <div
              key={field.name}
              className={
                long
                  ? 'grid gap-1 py-2 first:pt-0 last:pb-0'
                  : 'grid gap-1 py-2 first:pt-0 last:pb-0 @xs:grid-cols-[minmax(0,7rem)_minmax(0,1fr)] @xs:items-center @xs:gap-x-3'
              }
              data-field={field.name}
              data-row={long ? 'long' : 'short'}
            >
              <FieldLabel field={field} told={provenance ? provenanceOf(field, drawer) : null} />
              <div className="flex min-w-0 flex-wrap items-center gap-2">
                {custom
                  ? custom({ field, live })
                  : !setterIsValue && <Value shape={field.shape} value={field.value} inline={!long} />}
                {own.map((command) => draw(command, command === setter ? field : undefined))}
              </div>
            </div>
          )
        })}
      </CardContent>
      <CardFooter className="flex flex-col items-stretch gap-2">
        {loose.length > 0 && (
          <div className="flex flex-wrap items-start gap-2">
            {settled.map((command) => draw(command))}
            {/* 撤不回来的收成一组、左边一道线隔开：折行时线跟着它们走，不会单独留在上一行的末尾。 */}
            {final.length > 0 && (
              <div data-apart className={settled.length > 0 ? 'flex max-w-full min-w-0 flex-wrap items-start gap-2 border-l pl-3' : 'flex max-w-full min-w-0 flex-wrap items-start gap-2'}>
                {final.map((command) => draw(command))}
              </div>
            )}
          </div>
        )}
        <Receipt call={last} />
      </CardFooter>
      </ReceiptProvider>
    </Card>
  )
}

/** 声明的顺序，撤不回来的挪到末尾（各自内部仍是声明的顺序）。 */
function ordered(commands: readonly CommandView[]): CommandView[] {
  return [...commands.filter((command) => !command.irreversible), ...commands.filter((command) => command.irreversible)]
}

/*
 * 声明了留存的字段在展签旁有一个标记；没声明的没有，它只活在这一次打开里。标记一开始就画出，不在悬停时才出现，
 * 字段行不会因此挪动。说话的方式与命令的不可用原因相同：悬停或键盘聚焦时浮出那句话（provenance.ts 的
 * lifecycleOf），读屏器读 aria-label。
 * 浮层用 text-sm：shadcn 默认的 text-xs 是 12px，低于中文句子 14px 的下限。
 *
 * 展签是字段的标题，没有标题就是它的标识符：不从解释里裁一个分句出来当名字（defaults.rst 的“不知道的不猜”）。
 * 解释是人想知道更多时才读的话，在展签的悬停与键盘聚焦处；说来历时（told）那里换成整段来历，解释是其中一句。
 */
function FieldLabel({ field, told }: { field: FieldView; told: Provenance | null }) {
  const label = field.title ?? field.name
  const text = lifecycleOf(field)
  const name =
    told !== null ? (
      <Explained text={spoken(told)} content={<Told told={told} />}>
        {label}
      </Explained>
    ) : field.description === null ? (
      label
    ) : (
      <Explained text={field.description}>{label}</Explained>
    )
  if (text === null) return <span className="text-sm text-muted-foreground">{name}</span>
  if (told !== null || field.description !== null) {
    return (
      <span className="text-sm text-muted-foreground">
        {name}
        <LifecycleMark text={text} />
      </span>
    )
  }
  // 展签正好占满一行时，标记会被单独挤到下一行；最后一个字与标记不分开，标记总跟着文字。
  const last = [...label].at(-1) ?? ''
  return (
    <span className="text-sm text-muted-foreground">
      {label.slice(0, label.length - last.length)}
      <span className="whitespace-nowrap">
        {last}
        <LifecycleMark text={text} />
      </span>
    </span>
  )
}

/** 带着解释的展签：悬停或键盘聚焦时浮出解释（或给定的内容），读屏器把 text 读作这个名字的描述。 */
function Explained({ text, content = text, children }: { text: string; content?: ReactNode; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const triggerId = useId()
  return (
    <Tooltip open={open} onOpenChange={setOpen} triggerId={triggerId}>
      <TooltipTrigger
        id={triggerId}
        onFocusCapture={() => setOpen(true)}
        onBlurCapture={() => setOpen(false)}
        render={<span tabIndex={0} aria-description={text} className="underline decoration-dotted underline-offset-4" />}
      >
        {children}
      </TooltipTrigger>
      <TooltipContent role="tooltip" className="max-w-80 text-sm">{content}</TooltipContent>
    </Tooltip>
  )
}

/** 来历一句一行：标识符等宽（它就是代码里那个词），其后是标题、解释、类型与约束和标记、留存、由哪一项画出。 */
function Told({ told }: { told: Provenance }) {
  return (
    <span className="grid gap-1" data-provenance={told.name}>
      <span>
        <code className="font-mono">{told.name}</code>
        {told.title !== null && `（${told.title}）`}
      </span>
      {told.description !== null && <span>{told.description}</span>}
      <span>{told.facts}</span>
      {told.lifecycle !== null && <span>{told.lifecycle}</span>}
      <span>{told.drawn}</span>
    </span>
  )
}

function LifecycleMark({ text }: { text: string }) {
  const [open, setOpen] = useState(false)
  const triggerId = useId()
  // 标记允许程序聚焦，不把说明的可见性限制在 focus-visible；标记卸载时一并结束浮层状态。
  return (
    <Tooltip open={open} onOpenChange={setOpen} triggerId={triggerId}>
      <TooltipTrigger
        id={triggerId}
        onFocusCapture={() => setOpen(true)}
        onBlurCapture={() => setOpen(false)}
        render={
          <span tabIndex={0} role="img" aria-label={text} data-lifecycle={text} className="ml-1 inline-flex align-text-bottom">
            <HardDrive aria-hidden="true" className="size-4" />
          </span>
        }
      />
      <TooltipContent role="tooltip" className="text-sm">{text}</TooltipContent>
    </Tooltip>
  )
}
