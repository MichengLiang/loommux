import { useId, useState } from 'react'

import {
  NumberField,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@/components/reui/number-field'
import { Slider } from '@/components/ui/slider'

import { commitOnEnter } from './commit-on-enter'

/**
 * 范围型旋钮：滑块粗调，数值框细调，两边是同一个值。照 ReUI 的 c-slider-7（Slider synced with number input）搭，
 * 数值框换成 ReUI 的 Number Field：c-slider-7 的普通 Input 清空时被 Number 读成 0，滑块跳到 0；NumberField 清空交回 null。
 *
 * 数值框只在“提交”时写设置（onValueCommitted：离开框、按 Enter、松开加减按钮、按上下键）：敲 15 的半路不先把字号设成 1。
 * 框清空交回 null：没有声明 none 的旋钮不写，离开时框里显示回当前值。
 *
 * 滑块也只在提交时写设置（松手、按键）。这几个旋钮改的正是设置页自己的版面：字号让整页按 rem 缩放，
 * 行宽超过正文栏的默认宽度以后撑宽这一栏，边拖边写时滑块在指针底下挪动，值来回跳。拖动途中的值是
 * draft，滑块与数值框都显示它，松手才交给 onChange。
 * 滑块传一个元素的数组：shadcn 的包装把单个数字当成两头的区间。Base UI 的 Slider 上 Label 的 htmlFor 只够到根元素，
 * 名字用 aria-labelledby 给（ReUI 的 slider 说明）。
 *
 * 声明了 none 的旋钮，滑块在 max 之后再多一格，那一格就是 null，读屏念 none 的字；数值框在 null 时空着、占位写 none
 * 的字，清空再离开也是 null：框里没有数，正是“不给数”。
 */
export function RangeInput({
  name,
  min,
  max,
  step,
  unit,
  none,
  value,
  onChange,
}: {
  name: string
  min: number
  max: number
  step: number
  unit: string
  none?: string
  value: number | null
  onChange: (value: number | null) => void
}) {
  const label = useId()
  // undefined：没在拖；null 是“不给数”那一格，也是一个能拖到的值。
  const [draft, setDraft] = useState<number | null | undefined>(undefined)
  const shown = draft === undefined ? value : draft
  // 步长 0.05 时滑块交回的数带着浮点的尾巴（1.7000000000000002）：按步长的小数位数收齐再写。
  const digits = (String(step).split('.')[1] ?? '').length
  const settle = (next: number) => Number(next.toFixed(digits))
  const end = none === undefined ? max : settle(max + step)
  const fromSlider = (next: number | readonly number[]) => {
    const at = Array.isArray(next) ? next[0] : (next as number)
    return at > max ? null : settle(at)
  }
  return (
    <div className="flex w-full items-center gap-3 sm:w-auto">
      <span id={label} className="sr-only">
        {name}
      </span>
      {/* 窄屏让滑块使用剩余宽度，数值框仍保持可输入的尺寸；宽屏恢复固定长度。 */}
      <div className="min-w-0 flex-1 sm:w-40 sm:flex-none">
        <Slider
          aria-labelledby={label}
          min={min}
          max={end}
          step={step}
          value={[shown ?? end]}
          onValueChange={(next) => setDraft(fromSlider(next))}
          onValueCommitted={(next) => {
            setDraft(undefined)
            onChange(fromSlider(next))
          }}
          getAriaValueText={
            none === undefined ? undefined : (formatted, at) => (at > max ? none : formatted)
          }
        />
      </div>
      <NumberField
        size="sm"
        className="w-24 shrink-0"
        min={min}
        max={max}
        step={step}
        value={shown}
        format={{ maximumFractionDigits: digits }}
        onValueCommitted={(next) => {
          if (next !== null) onChange(settle(next))
          else if (none !== undefined) onChange(null)
        }}
      >
        <NumberFieldGroup>
          <NumberFieldDecrement aria-label={`${name}减一档`} />
          <NumberFieldInput aria-label={name} placeholder={none} onKeyDown={commitOnEnter} />
          <NumberFieldIncrement aria-label={`${name}加一档`} />
        </NumberFieldGroup>
      </NumberField>
      <span className="text-muted-foreground w-6 text-sm">{shown === null ? '' : unit}</span>
    </div>
  )
}
