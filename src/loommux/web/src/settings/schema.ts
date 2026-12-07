import type { SettingControl, SettingValue } from './control'

const modules = import.meta.glob<{ control: SettingControl }>('./controls/*.ts', { eager: true })

export const CONTROLS = Object.values(modules)
  .map((module) => module.control)
  .sort((a, b) => a.order - b.order)

export type Settings = Record<
  (typeof CONTROLS)[number]['key'],
  (typeof CONTROLS)[number]['fallback']
>

export const DEFAULTS: Settings = Object.fromEntries(
  CONTROLS.map((control) => [control.key, control.fallback]),
)

/** 两个设置值是不是同一个：列表按内容比，不按身份（读回的、复位的都是新数组）。 */
export function sameSetting(a: SettingValue, b: SettingValue): boolean {
  if (Array.isArray(a) && Array.isArray(b))
    return a.length === b.length && a.every((item, index) => item === b[index])
  return a === b
}
