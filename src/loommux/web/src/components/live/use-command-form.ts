import type { CommandView, Shape } from '@hypermorph/view'
import { useRef, useState } from 'react'
import { type FieldErrors, type Resolver, type UseFormReturn, useForm } from 'react-hook-form'
import type { Live, Outcome } from './use-live'
import { type Violation, validateCommand, violationField, violationText } from './validation'

/*
 * 一条命令的表单：React Hook Form 接上从描述来的检查（见 validation.ts）。生成的表单（CommandControl）与应用
 * 自己写的表单用同一个钩子，规则只有注解里那一份，报错只有 violationText 那一个说法。
 *
 * 两种灰不混成一个开关：``available``、``reason`` 只看守卫；值不合格由检查挡住提交，报错落在字段上。
 */

type Values = Record<string, unknown>

export interface CommandForm {
  form: UseFormReturn<Values>
  /** 守卫此刻放不放行；与值合不合格无关。 */
  available: boolean
  /** 守卫给出的原因；可以按时为 null。 */
  reason: string | null
  /** 参数名到报错的句子；没有报错的参数不在里面。 */
  errors: Record<string, string>
  /** 落不到参数上的失败：方法体的拒绝、守卫在排队期间翻转、调用者不合格；没有时为 null。 */
  failure: string | null
  /**
   * 检查后发出命令，交回 ``Outcome``。守卫不放行时不发出，交回带着原因的失败；值不合格时不发出，报错落在字段上，
   * 交回的失败带着这些违规。Runtime 拒绝时，违规落到对应的参数上，其余落在 ``failure``。
   */
  submit(): Promise<Outcome>
  /** 回到参数的默认值（与 ``values`` 选项给的值）重新开始，清掉报错。 */
  reset(): void
}

/**
 * ``values`` 是起始值，盖在参数的默认值之上（设值器从字段的当前值改起）。检查在离开一个输入框时第一次运行，
 * 此后每次修改都运行：人在按下提交之前就看到“不能小于 10”。“没给”（必填参数空着）在第一次提交之前不交出：
 * 点进去看一看再离开不是错，整张表单齐不齐是交表那一刻的事（ui-projection.rst 的“表单”一节）。
 */
export function useCommandForm(live: Live, command: CommandView, { values }: { values?: Values } = {}): CommandForm {
  const initial = { ...defaults(command), ...values }
  // 解析器只建一次，读的是最新的命令：OptionsFrom 的取值随每一帧变。
  const latest = useRef({ command, initial })
  latest.current = { command, initial }
  const [resolver] = useState(() => {
    const resolve: Resolver<Values> = async (submitted) => {
      const errors = fieldErrors(latest.current.command, validateCommand(latest.current.command, submitted))
      return Object.keys(errors).length === 0 ? { values: submitted, errors: {} } : { values: {}, errors }
    }
    return resolve
  })
  const form = useForm<Values>({ defaultValues: initial, resolver, mode: 'onTouched' })
  const { errors: found, isSubmitted } = form.formState

  const submit = async (): Promise<Outcome> => {
    const current = latest.current.command
    if (!current.available) return { ok: false, failure: 'local', status: 0, message: current.unavailable ?? '' }
    const sent: { outcome?: Outcome } = {}
    await form.handleSubmit(async (checked) => {
      const outcome = await live.invoke(current, checked)
      if (!outcome.ok) place(form, current, outcome)
      sent.outcome = outcome
    })()
    if (sent.outcome !== undefined) return sent.outcome
    const violations = validateCommand(current, form.getValues())
    return { ok: false, failure: 'local', status: 0, message: violations.map((violation) => say(current, violation)).join('；'), violations }
  }

  return {
    form,
    available: command.available,
    reason: command.unavailable,
    errors: Object.fromEntries(
      Object.entries(found).flatMap(([name, error]) =>
        name === 'root' || typeof error?.message !== 'string' || (error.type === MISSING && !isSubmitted) ? [] : [[name, error.message]],
      ),
    ),
    failure: found.root?.message ?? null,
    submit,
    reset: () => form.reset(latest.current.initial),
  }
}

function defaults(command: CommandView): Values {
  // 默认值是 None 的参数（X | None = None）不进起始值：输入框空着就是“不给”（OptionalInput），不给时 Python 那边取的
  // 正是这个 None，结果一样；放进去，文字框会把 null 写成 “null”。
  return Object.fromEntries(
    command.parameters.filter((parameter) => parameter.hasDefault && parameter.default !== null).map((parameter) => [parameter.name, parameter.default]),
  )
}

/** “没给”这一种报错的类型：参数自己空着，不是它里面缺了一项（那是给错了）。 */
const MISSING = 'missing'

function missing(violation: Violation): boolean {
  return violation.keyword === 'required' && violation.path.length === 0
}

/** 一条违规的句子：参数里面的那一节照这个参数的形状用标题说（第几项、哪个字段）。 */
function say(command: CommandView, violation: Violation): string {
  const name = violationField(violation)
  const shape: Shape | undefined = command.parameters.find((parameter) => parameter.name === name)?.shape
  return violationText(violation, shape)
}

/** 同一个参数的几条违规连成一句；落不到参数上的放在 root。参数只是没给时记作 MISSING。 */
function fieldErrors(command: CommandView, violations: Violation[]): FieldErrors<Values> {
  const grouped = new Map<string, Violation[]>()
  for (const violation of violations) {
    const name = violationField(violation) ?? 'root'
    grouped.set(name, [...(grouped.get(name) ?? []), violation])
  }
  return Object.fromEntries(
    [...grouped].map(([name, found]) => [
      name,
      { type: found.every(missing) ? MISSING : 'violation', message: found.map((violation) => say(command, violation)).join('；') },
    ]),
  )
}

/** Runtime 的违规落到对应的参数上；调用者不合格这类落不到表单字段上的，与没有违规的失败一起放在 root。 */
function place(form: UseFormReturn<Values>, command: CommandView, outcome: Extract<Outcome, { ok: false }>) {
  const drawn = new Set(command.parameters.map((parameter) => parameter.name))
  const loose: string[] = []
  for (const violation of outcome.violations ?? []) {
    const name = violationField(violation)
    if (name !== null && drawn.has(name)) form.setError(name, { type: 'runtime', message: say(command, violation) })
    else loose.push(say(command, violation))
  }
  if (outcome.violations === undefined || loose.length > 0) {
    form.setError('root', { type: 'runtime', message: loose.length > 0 ? loose.join('；') : outcome.message })
  }
}
