import type { KeyboardEvent } from 'react'

/**
 * 数值框敲完按 Enter 就提交，焦点留在框里。Base UI 的 NumberField 只在离开框时提交、整理框里的字，Enter 它不管，
 * 所以离开一下再回来。输入法里按 Enter 是在选字，不算。
 */
export function commitOnEnter(event: KeyboardEvent<HTMLInputElement>) {
  if (event.key !== 'Enter' || event.nativeEvent.isComposing) return
  const input = event.currentTarget
  input.blur()
  input.focus({ preventScroll: true })
}
