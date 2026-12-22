export type SettingsRoot = {
  classList: { toggle: (token: string, force: boolean) => boolean }
  style: { setProperty: (property: string, value: string) => void }
  setAttribute: (name: string, value: string) => void
}

type ControlBase = {
  /** 存储里的键，也是 Settings 类型上的字段名；同一份设置里不重复。 */
  key: string
  /** 设置页上这一行的名字，也是控件的无障碍名称。 */
  label: string
  /** 名字下面那一句：改了它，界面会怎样。 */
  desc: string
  /** 设置页上归哪一组；分组和顺序也属于旋钮，页面不维护第二份 key 清单。 */
  section: string
  /** 旋钮之间的先后：设置页按它排，组的先后取组里第一个旋钮的位置。 */
  order: number
}

/** 从几个选项里选一个：设置页画成分段控件。 */
type ChoiceControl<Value extends string | number = string | number> = ControlBase & {
  kind: 'choice'
  options: readonly { value: Value; label: string }[]
  fallback: Value
  /**
   * 把值写到根元素。运行时调用它，首帧生成器也把它序列化进首帧脚本，所以只能引用参数、函数内常量和浏览器全局。
   * 值由组件用 useSettings 读、根元素上没有要写的，函数体留空。
   */
  apply: (root: SettingsRoot, value: Value) => void
}

/**
 * 一列由人自己填的值：选项事先列不全，分段控件表达不了。设置页画成多选 chips，
 * 下拉里给 suggestions，也收不在建议里的新值。
 */
type ListControl = ControlBase & {
  kind: 'list'
  fallback: readonly string[]
  suggestions: readonly string[]
  /** 把人输入的一项整理成存储的写法；整理不成时交回 null，这一项不收。只在设置页运行，不进首帧。 */
  normalize: (input: string) => string | null
  /** 同 choice 的 apply：也进首帧脚本，必须自包含。 */
  apply: (root: SettingsRoot, value: readonly string[]) => void
}

/**
 * 一段连续的数：字号、行高、行宽这类值在两端之间都成立，分段控件只放得下几档。
 * 设置页画成滑块加数值框；读回的数超出 [min, max] 时取 fallback。
 */
type RangeBase = ControlBase & {
  kind: 'range'
  min: number
  max: number
  step: number
  /** 数值框后面写的单位，只用来显示。 */
  unit: string
}

type RangeControl = RangeBase &
  (
    | {
        none?: undefined
        fallback: number
        /** 同 choice 的 apply：也进首帧脚本，必须自包含。 */
        apply: (root: SettingsRoot, value: number) => void
      }
    | {
        /**
         * 滑块在 max 之后再多一格，值存成 null：不给数，交给所在的版面。这一格在设置页上读作这里的字，
         * 例如行宽的「不限」。
         */
        none: string
        fallback: number | null
        /** 同 choice 的 apply：也进首帧脚本，必须自包含。 */
        apply: (root: SettingsRoot, value: number | null) => void
      }
  )

export type SettingControl<Value extends string | number = string | number> =
  | ChoiceControl<Value>
  | ListControl
  | RangeControl

export type SettingValue = string | number | readonly string[] | null

/**
 * fits 要看的那几样：种类，以及 range 的两端与 none（有它就收 null）。store 直接交旋钮本身，
 * 首帧生成器把这几样写成字面量交给 fits。
 */
export type Shape = { kind: SettingControl['kind']; min?: number; max?: number; none?: string }

/**
 * 读回的值配不配这一种旋钮：存储是人也能改的，旧版本留下的形状、手改坏的值都退回默认，
 * 不交给 apply。store 与首帧脚本用这同一个函数，首帧由生成器把它序列化进 head，所以它也必须自包含。
 */
export function fits(shape: Shape, value: unknown): value is SettingValue {
  if (shape.kind === 'list')
    return Array.isArray(value) && value.every((item) => typeof item === 'string')
  if (shape.kind === 'range') {
    if (value === null) return shape.none !== undefined
    return (
      typeof value === 'number' &&
      value >= (shape.min ?? -Infinity) &&
      value <= (shape.max ?? Infinity)
    )
  }
  return typeof value === 'string' || typeof value === 'number'
}
