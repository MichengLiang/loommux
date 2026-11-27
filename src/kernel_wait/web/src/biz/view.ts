/*
 * 从视图模型里读 kernel-wait 的字段与它们的说法。状态的中文（“执行中”“成功”）在 Python 里以 ValueTitles 声明过一次，
 * 经描述到这里：页面照形状读，不另抄一份（一个萝卜一个坑）。
 */
import type { FieldView, ObjectView, Shape } from '@hypermorph/view'

import { choiceWords } from '@/components/live/shape-value'

/** 名为 name 的字段；视图还没到或没有这个字段时为 undefined。 */
export const fieldOf = (view: ObjectView | null, name: string): FieldView | undefined =>
  view?.fields.find((field) => field.name === name)

/** 记录（可以包在可选里）里名为 name 的成员的形状；映射往下看它的值。 */
export function memberOf(shape: Shape | undefined, name: string): Shape | undefined {
  if (shape === undefined) return undefined
  if (shape.kind === 'optional') return memberOf(shape.inner, name)
  if (shape.kind === 'mapping') return memberOf(shape.values, name)
  if (shape.kind === 'record') return shape.fields.find((field) => field.name === name)?.shape
  return undefined
}

/** 一个有限取值在声明处的说法；没说时是取值本身。 */
export function said(shape: Shape | undefined, value: unknown): string {
  if (shape === undefined) return String(value)
  return choiceWords(shape, value).title ?? String(value)
}
