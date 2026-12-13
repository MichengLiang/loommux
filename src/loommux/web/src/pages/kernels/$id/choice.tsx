/* 几个里选一个的分段控件：选中的托起，悬停压暗（showhouse 的 02 号书《选中与悬停》）。 */
import type { ReactNode } from 'react'

import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'

export function Choice<T extends string>({
  label,
  value,
  options,
  onChoose,
}: {
  label: string
  value: T
  options: readonly (readonly [T, ReactNode])[]
  onChoose: (value: T) => void
}) {
  return (
    <ToggleGroup
      multiple={false}
      size="sm"
      aria-label={label}
      className="bg-muted shrink-0 gap-0.5 rounded-lg p-0.5"
      value={[value]}
      // 再按一次已经按下的那一个会得到空数组：总有一个值，忽略它。
      onValueChange={([next]) => next && onChoose(next as T)}
    >
      {options.map(([each, words]) => (
        <ToggleGroupItem
          key={each}
          value={each}
          className="text-muted-foreground hover:bg-press aria-pressed:bg-card aria-pressed:text-foreground aria-pressed:shadow-raise h-7 gap-1.5 tabular-nums"
        >
          {words}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}
