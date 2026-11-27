import type { CommandView, FieldView, ParameterView, Shape } from '@hypermorph/view'
import { markOf } from '@hypermorph/view'
import { type ReactNode, useId, useState } from 'react'
import { Controller, type UseFormReturn } from 'react-hook-form'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Popover, PopoverContent, PopoverDescription, PopoverHeader, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Control, type ControlProps } from './matching'
import { ParameterInput } from './parameter-input'
import { type CommandProvenance, commandProvenanceOf, spokenCommand } from './provenance'
import { useReceipt } from './receipt'
import { choiceWords, isLong } from './shape-value'
import { useCommandForm } from './use-command-form'
import type { Live, Outcome } from './use-live'

/*
 * 默认的按（docs/explanation/matching/defaults.rst 的“按的默认”）：CommandControl 是按一条命令的那一格，控件经
 * <Control> 按操作形状查表；action、choice、form 三种登记在 defaultMatching.controls（matching.tsx）。
 *
 * - 按钮上的字是命令说明的摘要行（docstring 第一行），Python 自己的习惯：摘要行就是它叫什么。不从一句话里按标点
 *   裁出第一个分句当名字：那是替写的人猜（defaults.rst 的“不知道的不猜”）。
 * - 不可用的命令变灰，悬停或聚焦时显示守卫给出的原因：同一句话也是 Runtime
 *   拒绝时的理由。控件不用原生 disabled，那样它离开 Tab 顺序，键盘与读屏的人停不到它、
 *   听不到原因；它带 aria-disabled，经 aria-describedby 指向写着原因的元素，按下什么都不做。
 * - 撤不回来的命令先确认，并用 destructive 令牌；确认是一个对话框，这一次遮住别的东西是有意的。
 * - 设值器画在字段那一行，``field`` 是它设定的字段：取值有限时是一组分段选项，当前值就是选中的那一个；
 *   布尔是一个开关；其余是表单、打开时填好当前值。
 * - 带参数的命令：只有一个单行文字参数的，面板上一个输入框连着按钮；其余在按钮旁浮出一张小表单，不遮住
 *   正在操作的对象。
 * - 调用的结果写进面板底部的回执（receipt.tsx）；不在 LiveObjectView 里、没有回执时，被拒的原因写在按钮旁。
 * - ``provenance`` 打开时（检查器），悬停或聚焦这一格浮出命令的来历（provenance.ts），不可用的原因在其中最后一行。
 */

export function commandLabel(command: CommandView): string {
  // 摘要行末的句号是句子的标点，不是名字的一部分。
  return command.description?.trim().replace(/[。．.]+$/u, '') || command.name
}

/**
 * 表单头上给人读的说明：docstring 摘要行之后的解释，去掉 reST 字段（``:param``、``:raises`` 等）。
 * 摘要行已经是按钮与表单的标题，参数的说明已经在各个输入框下面，都不必再读一遍；剩下没有话时就不写。
 * 源码里按行宽折的行在同一段里接回去：汉字之间直接相连，其余补一个空格；段落之间仍空一行。
 */
function explanation(command: CommandView): string | null {
  const lines = (command.docstring ?? '').split('\n')
  const summary = lines.findIndex((line) => line.trim() !== '')
  if (summary === -1) return null
  const text = lines
    .slice(summary + 1)
    .join('\n')
    .split(/\n\s*\n/)
    .filter((paragraph) => paragraph.trim() !== '' && !paragraph.trimStart().startsWith(':'))
    .map((paragraph) =>
      paragraph.trim().replace(/\s*\n\s*/g, (_, offset: number, whole: string) => (/[\u3000-\u9fff\uff00-\uffef]/.test(whole[offset - 1] ?? '') ? '' : ' ')),
    )
    .join('\n\n')
  return text === '' ? null : text
}

/** 唯一参数是布尔：作为设值器时画成开关。 */
function isToggle(command: CommandView): boolean {
  return command.parameters.length === 1 && command.parameters[0].shape.kind === 'toggle'
}

/** 画成设值器时，控件自己就显示了字段的当前值，字段那一行不必再另外显示一次。 */
export function drawsValue(command: CommandView): boolean {
  return command.kind === 'choice' || isToggle(command)
}

const ENDED = '这个对象已经结束，不再接受命令'

/**
 * 按下命令的那个元素（按钮、分段选项、选择框、开关）要带的无障碍属性，控件把它摊在触发元素上：此刻不可用时带
 * aria-disabled；aria-describedby 列出读屏器要读的描述（不可用的原因、说来历时的来历），没有描述时不带。
 */
export type TriggerProps = { 'aria-disabled'?: true; 'aria-describedby'?: string }

// 底座组件的灰只认原生 :disabled；aria-disabled 的灰由这里给，registry 不要求应用改底座。
const BLOCKED = 'aria-disabled:cursor-not-allowed aria-disabled:opacity-50'

// 按钮与选择框最宽只到容器宽：名字长时截断加省略号，完整的名字是按钮的文字（可访问名称）也在悬停提示里。
// 示例与应用的摘要行可以是一整句话，不截断就会撑出卡片（设计不允许静默裁切，截断要看得到全文）。
const NAMED = 'max-w-full min-w-0'

/** 按钮里的名字：放不下时截断，悬停看全。 */
function Name({ label }: { label: string }) {
  return <span className="truncate">{label}</span>
}

// 分段选项：当前值托起（持久态），悬停只按下（瞬态），两者方向相反；令牌是壳的 --raise 与 --press。没有壳的应用落到
// shadcn 的标准令牌（docs/explanation/frontend-baseline.rst“渲染组件不靠壳”）：按下是 muted，托起是一圈 border。
const SEGMENT =
  'text-muted-foreground hover:bg-[var(--press,var(--muted))] aria-checked:bg-background aria-checked:text-foreground aria-checked:shadow-[var(--raise,0_0_0_1px_var(--border))] aria-checked:hover:bg-background'

// 变体与尺寸标记供应用设置按钮样式与可读字号；它们属于渲染结果，不是领域状态。
export function CommandControl({
  command: described,
  live,
  field,
  provenance = false,
}: {
  command: CommandView
  live: Live
  field?: FieldView
  provenance?: boolean
}) {
  const [message, setMessage] = useState<string | null>(null)
  const reasonId = useId()
  const toldId = useId()
  const record = useReceipt()
  // 观察结束后对象已经离开 Runtime；按钮沿用不可用的同一条路径变灰并说明原因。
  const command = live.status === 'closed' ? { ...described, available: false, unavailable: ENDED } : described
  const told = provenance ? commandProvenanceOf(command, explanation(command)) : null
  const describedBy = [command.unavailable === null ? null : reasonId, told === null ? null : toldId].filter((id) => id !== null).join(' ')
  const triggerProps: TriggerProps = {
    ...(command.available ? {} : { 'aria-disabled': true }),
    ...(describedBy === '' ? {} : { 'aria-describedby': describedBy }),
  }
  const run = async (values?: Record<string, unknown>): Promise<Outcome> => {
    const outcome = await live.invoke(command, values)
    if (record !== null) record({ label: commandLabel(command), outcome, result: command.result })
    else setMessage(outcome.ok ? null : outcome.message)
    return outcome
  }
  const control = <Control command={command} live={live} field={field} run={run} triggerProps={triggerProps} />
  return (
    <div className="flex max-w-full min-w-0 flex-col gap-1" data-command={command.name}>
      {command.unavailable === null && told === null ? control : (
        <Hint reasonId={reasonId} toldId={toldId} reason={command.unavailable} told={told}>
          {control}
        </Hint>
      )}
      {record === null && message && (
        <p role="alert" className="max-w-56 text-sm text-destructive">
          {message}
        </p>
      )}
    </div>
  )
}

/**
 * 不可用的原因与来历各写一处，交给两位读者：只给读屏的元素（触发元素的 aria-describedby 指向它们）与悬停、聚焦时
 * 的浮层。浮层关着时不在文档里，所以读屏的那一份另外常驻。说来历时浮层写整段来历，原因是其中最后一行。
 * 浮层挂在包着控件的元素上：控件聚焦的 focus 事件冒泡到它，指针悬停在 aria-disabled 的控件上也照常经过它。
 */
function Hint({
  reasonId,
  toldId,
  reason,
  told,
  children,
}: {
  reasonId: string
  toldId: string
  reason: string | null
  told: CommandProvenance | null
  children: ReactNode
}) {
  const [open, setOpen] = useState(false)
  const triggerId = `${reasonId}-trigger`
  // 原因是中文句子：浮层用 text-sm，shadcn 默认的 text-xs 是 12px，低于中文句子 14px 的下限。
  // 聚焦可能来自程序，不一定满足 focus-visible；捕获子控件的焦点，保证聚焦就能读到守卫原因。
  // 来历是一大段，只在要看它的时候出现：键盘走到按钮这类元素（focus-visible）时随聚焦打开，在输入框里打字时不打开；
  // 按下这一格就收起，按了就让开，不挡着回执与别的控件。
  // 宽度不超过定位器给的可用宽度（Base UI 的 --available-width），窄屏上放得下，不撑出页面。
  return (
    <>
      <Tooltip open={open} onOpenChange={setOpen} triggerId={triggerId}>
        <TooltipTrigger
          id={triggerId}
          onFocusCapture={(event) => {
            if (told === null || (event.target.matches(':focus-visible') && !event.target.matches(EDITABLE))) setOpen(true)
          }}
          onBlurCapture={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false)
          }}
          onPointerDownCapture={() => told !== null && setOpen(false)}
          render={<span className="inline-flex w-fit max-w-full min-w-0">{children}</span>}
        />
        <TooltipContent role="tooltip" className={told === null ? 'max-w-(--available-width) text-sm' : 'max-w-[min(24rem,var(--available-width))] text-sm'}>
          {told === null ? reason : <CommandTold told={told} reason={reason} />}
        </TooltipContent>
      </Tooltip>
      {reason !== null && (
        <span id={reasonId} className="sr-only">
          {reason}
        </span>
      )}
      {told !== null && (
        <span id={toldId} className="sr-only">
          {spokenCommand(told)}
        </span>
      )}
    </>
  )
}

/** 往里打字的元素：在它们里面拿到焦点不算“要看来历”。 */
const EDITABLE = 'input, textarea, select, [contenteditable]'

/** 命令的来历一句一行，次序照 help：标识符（等宽，它就是代码里那个词）、说明、取值约束、调用者、改动、撤不回来；再加由谁画出。 */
function CommandTold({ told, reason }: { told: CommandProvenance; reason: string | null }) {
  return (
    <span className="grid gap-1" data-provenance={told.name}>
      <code className="font-mono">{told.name}</code>
      {told.summary !== null && <span>{told.summary}</span>}
      {told.explanation !== null && <span className="whitespace-pre-line">{told.explanation}</span>}
      {told.parameters.length > 0 && (
        <span className="grid">
          <span>取值约束：</span>
          {told.parameters.map((line) => (
            <span key={line} className="pl-4">
              {line}
            </span>
          ))}
        </span>
      )}
      {told.caller !== null && <span>{told.caller}</span>}
      {told.modifies !== null && <span>{told.modifies}</span>}
      {told.irreversible !== null && <span>{told.irreversible}</span>}
      <span>{told.drawn}</span>
      {reason !== null && <span>{`此刻不可用：${reason}`}</span>}
    </span>
  )
}

export type Run = (values?: Record<string, unknown>) => Promise<Outcome>

/** 没有参数的命令：一个按钮；撤不回来的先确认。 */
export function ActionControl({ command, run, triggerProps }: ControlProps) {
  const label = commandLabel(command)
  const [open, setOpen] = useState(false)
  if (!command.irreversible) {
    return (
      <Button size="sm" variant="outline" data-size="sm" data-variant="outline" className={`${BLOCKED} ${NAMED}`} title={label} {...triggerProps} onClick={() => command.available && run()}>
        <Name label={label} />
      </Button>
    )
  }
  return (
    <AlertDialog open={open} onOpenChange={(next) => setOpen(next && command.available)}>
      <AlertDialogTrigger
        render={
          <Button size="sm" variant="destructive" data-size="sm" data-variant="destructive" className={`${BLOCKED} ${NAMED}`} title={label} {...triggerProps}>
            <Name label={label} />
          </Button>
        }
      />
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{label}？这件事撤不回来</AlertDialogTitle>
          {explanation(command) && <AlertDialogDescription className="whitespace-pre-line">{explanation(command)}</AlertDialogDescription>}
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>再想想</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            title={`确定${label}`}
            className={NAMED}
            onClick={() => {
              void run()
              setOpen(false)
            }}
          >
            <Name label={`确定${label}`} />
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

/**
 * 唯一参数取值有限：取值少时每个一个按钮，取值来自状态或较多时用选择框。
 * 作为设值器时两者都受字段的当前值控制，按下的那一个就是它。
 * 选项上写取值的标题（ValueTitles），提交的仍是原来的取值。
 */
export function ChoiceControl({ command, run, field, triggerProps }: ControlProps) {
  const [parameter] = command.parameters
  const shape = parameter.shape as Extract<Shape, { kind: 'choice' }>
  const label = commandLabel(command)
  const [open, setOpen] = useState(false)
  const titled = (value: unknown) => choiceWords(shape, value).title ?? String(value)
  // 控件只认字符串，取值可以是数字或布尔；按字符串找回原值再交给命令。不可用时什么都不交：
  // 选择框关着时也能按字母键直接选中一项，不经过打开。
  const choose = (picked: string | null) => {
    if (picked === null || !command.available) return
    const value = shape.values.find((candidate) => String(candidate) === picked)
    if (value !== undefined) void run({ [parameter.name]: value })
  }
  const current = field === undefined ? undefined : String(field.value)
  if (field !== undefined && shape.source === null && shape.values.length <= 4) {
    // 单值设值器表达“当前选哪一个”，用 radio/checked，而不是可撤销按压的 pressed。状态语言照壳的约定分两条
    // 通道：当前值是持久态，托起（白底、描边与轻阴影，--raise）；悬停是瞬态，只按下一点亮度（--press）。
    // 两者方向相反，悬停在别的选项上时分得清哪一个才是当前值（原来两者都是 bg-muted，同一种底色）。
    return (
      <ToggleGroup
        multiple={false}
        size="sm"
        aria-label={label}
        className="gap-0.5 rounded-lg bg-muted/60 p-0.5"
        value={current === undefined ? [] : [current]}
        // 再按一次已经按下的那一个会得到空数组：设值器总有一个值，忽略它。
        onValueChange={([picked]) => picked && picked !== current && choose(picked)}
      >
        {shape.values.map((value) => (
          <ToggleGroupItem
            key={String(value)}
            value={String(value)}
            className={`${BLOCKED} ${SEGMENT}`}
            {...triggerProps}
            render={(buttonProps, buttonState) => (
              <button {...buttonProps} role="radio" aria-checked={buttonState.pressed} aria-pressed={undefined} />
            )}
          >
            {titled(value)}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
    )
  }
  if (shape.source === null && shape.values.length <= 4) {
    return (
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label={label}>
        <span className="mr-1 text-sm text-muted-foreground">{label}</span>
        {shape.values.map((value) => (
          <Button
            key={String(value)}
            size="xs"
            variant="secondary"
            data-size="xs"
            data-variant="secondary"
            className={BLOCKED}
            {...triggerProps}
            onClick={() => command.available && run({ [parameter.name]: value })}
          >
            {titled(value)}
          </Button>
        ))}
      </div>
    )
  }
  return (
    <Select
      items={shape.values.map((value) => ({ value: String(value), label: titled(value) }))}
      value={current}
      onValueChange={choose}
      open={open}
      onOpenChange={(next) => setOpen(next && command.available)}
    >
      <SelectTrigger size="sm" aria-label={label} title={label} className={`${BLOCKED} ${NAMED}`} {...triggerProps}>
        <SelectValue placeholder={label} />
      </SelectTrigger>
      <SelectContent>
        {shape.values.map((value) => (
          <SelectItem key={String(value)} value={String(value)}>
            {titled(value)}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

function ToggleSetter({ command, run, on, triggerProps }: { command: CommandView; run: Run; on: boolean; triggerProps: TriggerProps }) {
  const [parameter] = command.parameters
  return (
    <Switch
      checked={on}
      aria-label={commandLabel(command)}
      className={BLOCKED}
      {...triggerProps}
      onCheckedChange={(checked) => command.available && run({ [parameter.name]: checked })}
    />
  )
}

/**
 * 其余的命令，按情形分（模式匹配住在件里，table.rst 的“模式匹配住在件里”）：设值器的唯一参数是布尔时是字段那一行
 * 的开关；撤不回来的先在对话框里确认；只有一个单行文字参数的是面板上的输入框连着按钮；其余在按钮旁浮出小表单。
 */
export function FormControl({ command, live, field, run, triggerProps }: ControlProps) {
  if (field && isToggle(command)) return <ToggleSetter command={command} run={run} on={Boolean(field.value)} triggerProps={triggerProps} />
  if (command.irreversible) return <FormDialog command={command} live={live} field={field} triggerProps={triggerProps} />
  if (field === undefined && singleLine(command)) return <InlineForm command={command} live={live} triggerProps={triggerProps} />
  return <FormPopover command={command} live={live} field={field} triggerProps={triggerProps} />
}

/** 只有一个参数，它是单行的文字：可以分行的、标了文法的文字要多行输入框，放不进面板上的一行。 */
function singleLine(command: CommandView): boolean {
  if (command.parameters.length !== 1) return false
  const [only] = command.parameters
  return !only.variadic && only.shape.kind === 'text' && only.shape.format !== 'multiline' && markOf(only.shape, 'Language') === undefined
}

function startValues(command: CommandView, field?: FieldView): Record<string, unknown> {
  return {
    // 没有默认值的开关画出来是关着的；起始值就是画出来的那一个，不让人对着一个关着的开关读到“必须填写”。
    ...Object.fromEntries(command.parameters.filter((p) => !p.hasDefault && !p.variadic && p.shape.kind === 'toggle').map((p) => [p.name, false])),
    // 设值器的唯一参数就是字段的新值，打开时从当前值改起。
    ...(field === undefined ? {} : { [command.parameters[0].name]: field.value }),
  }
}

/**
 * 一条命令的表单：提交之后结果写进回执，没有回执时由表单自己的报错那一处说。
 * 表单与应用自己写的表单用同一个钩子：提交之前在字段旁说出值哪里不对，提交之后 Runtime 的拒绝落到同样的位置、
 * 说同一句话。
 */
function useForm(live: Live, command: CommandView, field?: FieldView) {
  const record = useReceipt()
  const form = useCommandForm(live, command, { values: startValues(command, field) })
  const label = commandLabel(command)
  const submit = async (): Promise<Outcome> => {
    const outcome = await form.submit()
    // 没发出去的（值不合格、守卫不放行）报错已经落在字段上，回执只记真正交给 Runtime 的那一次。
    if (record !== null && !(outcome.ok === false && outcome.failure === 'local')) record({ label, outcome, result: command.result })
    return outcome
  }
  return { ...form, submit, label }
}

/** 表单里的参数与落不到参数上的报错；对话框与浮层共用。浏览器自己的检查关掉（noValidate）：它的句子随浏览器语言，与 Runtime 说的不是一句话。 */
function FormBody({
  command,
  form,
  errors,
  failure,
  onSubmit,
  children,
}: {
  command: CommandView
  form: UseFormReturn<Record<string, unknown>>
  errors: Record<string, string>
  failure: string | null
  onSubmit: () => void
  children: ReactNode
}) {
  return (
    <form
      // 每个参数下面已经预留了一行报错（parameter-input.tsx），它本身就是参数之间的空白，这里只留一点间距。
      className="grid gap-2"
      noValidate
      onSubmit={(event) => {
        event.preventDefault()
        onSubmit()
      }}
    >
      {command.parameters.map((parameter) => (
        <Controller
          key={parameter.name}
          name={parameter.name}
          control={form.control}
          render={({ field: input }) => (
            <ParameterInput
              parameter={parameter}
              value={input.value}
              onChange={input.onChange}
              onBlur={input.onBlur}
              inputRef={input.ref}
              error={errors[parameter.name] ?? null}
            />
          )}
        />
      ))}
      {failure && (
        <p role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
      {children}
    </form>
  )
}

/**
 * 按钮旁浮出的小表单：它浮在面板上，不遮住正在操作的对象，人看得见自己填的值要落到哪一行。Esc 或点在外面关掉，
 * 焦点回到按钮（Base UI 的 Popover）。
 *
 * 参数里有长值（可以分行的文字、标了文法的文字）时，表单宽到读得下一行代码；--available-width 是 Base UI 量出的
 * 视口余量，窄屏时不越出它（defaults.rst 的“填的默认”）。
 */
function FormPopover({ command, live, field, triggerProps }: { command: CommandView; live: Live; field?: FieldView; triggerProps: TriggerProps }) {
  const { form, errors, failure, submit, reset, label } = useForm(live, command, field)
  const [open, setOpen] = useState(false)
  const told = explanation(command)
  const width = command.parameters.some((parameter) => isLong(parameter.shape)) ? 'w-[min(40rem,var(--available-width))]' : 'w-80'
  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        if (next && !command.available) return
        // 每次打开都从此刻的默认值与字段值开始，不带着上一次的草稿。
        if (next) reset()
        setOpen(next)
      }}
    >
      <PopoverTrigger
        render={
          <Button size="sm" variant="outline" data-size="sm" data-variant="outline" className={`${BLOCKED} ${NAMED}`} title={label} {...triggerProps}>
            <Name label={label} />
          </Button>
        }
      />
      <PopoverContent align="start" className={`${width} gap-3 p-3`} data-form={command.name}>
        <PopoverHeader>
          <PopoverTitle>{label}</PopoverTitle>
          {told && <PopoverDescription className="whitespace-pre-line">{told}</PopoverDescription>}
        </PopoverHeader>
        <FormBody command={command} form={form} errors={errors} failure={failure} onSubmit={() => void submit().then((outcome) => outcome.ok && setOpen(false))}>
          <div className="flex justify-end">
            <Button type="submit" size="sm" data-size="sm" data-variant="default" title={label} className={NAMED}>
              <Name label={label} />
            </Button>
          </div>
        </FormBody>
      </PopoverContent>
    </Popover>
  )
}

/**
 * 只有一个单行文字参数的命令：面板上一个输入框连着按钮，回车提交，不必为一句话打开什么。输入框的名字是参数的标题，
 * 例子是占位的字；成功以后清空，下一句从头写。
 *
 * 报错落在这一行下面预留的位置，说出来时面板上别的东西不动。字段上的报错（本地的检查、Runtime 的违规）总写在这里：
 * 没发出去的不进回执；落不到字段上的失败有回执时写在回执里，没有回执才写在这里。
 */
function InlineForm({ command, live, triggerProps }: { command: CommandView; live: Live; triggerProps: TriggerProps }) {
  const { form, errors, failure, submit, reset, label } = useForm(live, command)
  const record = useReceipt()
  const [parameter] = command.parameters as [ParameterView]
  const examples = parameter.shape.examples
  const error = errors[parameter.name] ?? (record === null ? failure : null)
  const errorId = useId()
  return (
    <form
      className="flex min-w-0 flex-wrap items-center gap-2"
      noValidate
      data-form={command.name}
      onSubmit={(event) => {
        event.preventDefault()
        if (!command.available) return
        void submit().then((outcome) => outcome.ok && reset())
      }}
    >
      <Controller
        name={parameter.name}
        control={form.control}
        render={({ field: input }) => (
          <Input
            ref={input.ref}
            value={typeof input.value === 'string' ? input.value : ''}
            onChange={(event) => input.onChange(event.target.value)}
            onBlur={input.onBlur}
            aria-label={parameter.title ?? parameter.name}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
            required={parameter.required}
            placeholder={examples !== undefined && examples.length > 0 ? String(examples[0]) : undefined}
            className="h-8 w-56 min-w-0"
          />
        )}
      />
      <Button type="submit" size="sm" variant="outline" data-size="sm" data-variant="outline" className={`${BLOCKED} ${NAMED}`} title={label} {...triggerProps}>
        <Name label={label} />
      </Button>
      <p id={errorId} role="alert" className="min-h-5 basis-full text-sm text-destructive">
        {error}
      </p>
    </form>
  )
}

/** 撤不回来、带参数的命令：表单本身就是确认，标题说出撤不回来，提交按钮写“确定……”，旁边可以“再想想”。 */
function FormDialog({ command, live, field, triggerProps }: { command: CommandView; live: Live; field?: FieldView; triggerProps: TriggerProps }) {
  const { form, errors, failure, submit, reset, label } = useForm(live, command, field)
  const [open, setOpen] = useState(false)
  const told = explanation(command)
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next && !command.available) return
        // 每次打开都从此刻的默认值与字段值开始，不带着上一次的草稿。
        if (next) reset()
        setOpen(next)
      }}
    >
      <DialogTrigger
        render={
          <Button size="sm" variant="destructive" data-size="sm" data-variant="destructive" className={`${BLOCKED} ${NAMED}`} title={label} {...triggerProps}>
            <Name label={label} />
          </Button>
        }
      />
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{label}？这件事撤不回来</DialogTitle>
          {told && <DialogDescription className="whitespace-pre-line">{told}</DialogDescription>}
        </DialogHeader>
        <FormBody command={command} form={form} errors={errors} failure={failure} onSubmit={() => void submit().then((outcome) => outcome.ok && setOpen(false))}>
          <DialogFooter>
            <DialogClose
              render={
                <Button type="button" variant="outline" data-size="default" data-variant="outline">
                  再想想
                </Button>
              }
            />
            <Button type="submit" variant="destructive" data-size="default" data-variant="destructive" title={`确定${label}`} className={NAMED}>
              <Name label={`确定${label}`} />
            </Button>
          </DialogFooter>
        </FormBody>
      </DialogContent>
    </Dialog>
  )
}
