/* 对着看的一边：名字一行，下面是占满余下高度的一块。两边的名字一样高，正文从同一条线开始。 */
import type { ReactNode } from 'react'

export function Card({
  title,
  note,
  aside,
  fill = false,
  children,
}: {
  title: string
  /** 名字后面的一句，例如有多少行；放不下时截断。 */
  note?: ReactNode
  aside?: ReactNode
  /** 不在对着看的两边里、自己占满一块时写。 */
  fill?: boolean
  children: ReactNode
}) {
  return (
    <div
      className={`bg-card flex min-h-0 flex-col rounded-xl border group-data-[compare=beside]/compare:h-full ${fill ? 'flex-1' : ''}`}
    >
      <div className="text-muted-foreground flex h-10 shrink-0 items-center gap-2 border-b pr-1.5 pl-3 text-sm">
        <h3 className="shrink-0">{title}</h3>
        <span className="min-w-0 flex-1 truncate tabular-nums">{note}</span>
        {aside}
      </div>
      {children}
    </div>
  )
}
