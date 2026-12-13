import type { ComponentProps, MouseEvent } from 'react'

import { Checkbox } from '@/components/ui/checkbox'

const stop = (event: MouseEvent) => event.stopPropagation()

/** 整行点得进去的表里，一行的勾。放它的格子写 relative：点得中的地方铺满整格，点偏一点，不会变成点这一行。 */
export function RowCheckbox({
  disabled,
  ...props
}: Omit<ComponentProps<typeof Checkbox>, 'className' | 'onClick' | 'onClickCapture'>) {
  return (
    <Checkbox
      {...props}
      disabled={disabled}
      className="static after:inset-0"
      onClick={stop}
      // 停用以后 Base UI 不再转交 onClick，点它就成了点这一行。
      onClickCapture={disabled ? stop : undefined}
    />
  )
}
