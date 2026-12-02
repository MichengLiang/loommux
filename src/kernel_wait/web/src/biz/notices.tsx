/* 环境对使用者说的话（体征这类开机装进 kernel 的工具）：格子跑着时说的归这一格，两格之间说的留到下一格。 */
import type { FieldView } from '@hypermorph/view'

import { TerminalLine } from '@/components/live/ansi'

export function Notices({ field }: { field: FieldView | undefined }) {
  const notices = (field?.value ?? []) as string[]
  if (field === undefined || notices.length === 0) return null
  return (
    <section aria-label={field.title ?? field.name} className="space-y-1">
      <h3 className="text-muted-foreground text-sm">{field.title ?? field.name}</h3>
      <ul className="space-y-1 font-mono text-sm">
        {notices.map((notice, index) => (
          <li key={index} className="wrap-anywhere">
            <TerminalLine text={notice} />
          </li>
        ))}
      </ul>
    </section>
  )
}
