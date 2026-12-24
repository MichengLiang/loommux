/* “超过多少分钟”那个框；清空就是不按它。 */
import type { ComponentProps } from 'react'

import {
  NumberField,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@/components/reui/number-field'

export function Minutes({
  label,
  onKeyDown,
  ...field
}: { label: string } & Pick<
  ComponentProps<typeof NumberField>,
  'value' | 'onValueChange' | 'onValueCommitted'
> &
  Pick<ComponentProps<typeof NumberFieldInput>, 'onKeyDown'>) {
  return (
    <div className="flex items-center gap-2">
      <NumberField
        size="sm"
        className="w-28"
        min={1}
        // 同 keeper/housekeeping/selection.py 的 Minutes：最长一年。
        max={365 * 24 * 60}
        format={{ maximumFractionDigits: 0 }}
        {...field}
      >
        <NumberFieldGroup>
          <NumberFieldDecrement aria-label={`${label}减一`} />
          <NumberFieldInput aria-label={label} placeholder="不限" onKeyDown={onKeyDown} />
          <NumberFieldIncrement aria-label={`${label}加一`} />
        </NumberFieldGroup>
      </NumberField>
      <span className="text-muted-foreground text-sm">分钟</span>
    </div>
  )
}
