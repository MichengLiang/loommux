import type { ReactNode } from 'react'

/**
 * 一行设置：左边名字与一句改了会怎样，右边控件。设置页为什么是一项一行、按小标题分组，
 * 见 showhouse 的 02 号书《设置页的形状》。
 */
export function Row({
  label,
  desc,
  changed,
  setting,
  kind,
  children,
}: {
  label: string
  desc: string
  changed: boolean
  /** 这一行是哪个旋钮、哪一种：e2e 按行认旋钮，不按控件的长相。 */
  setting: string
  kind: string
  children: ReactNode
}) {
  return (
    <div
      data-setting={setting}
      data-kind={kind}
      className="relative flex flex-wrap items-start justify-between gap-x-8 gap-y-3 py-5"
    >
      {/* 竖线标出与默认值不同的项：过一阵回来，不必记得自己改过哪几项。读屏念的是名字后面那段 sr-only。 */}
      {changed && (
        <span
          aria-hidden="true"
          className="bg-foreground absolute top-6 -left-5 h-5 w-0.5 rounded-full"
        />
      )}
      <div className="min-w-0 flex-1">
        <div className="text-sm font-medium">
          {label}
          {changed && <span className="sr-only">（已修改）</span>}
        </div>
        <div className="text-muted-foreground mt-1 text-sm">{desc}</div>
      </div>
      <div className="w-full min-w-0 sm:w-auto sm:shrink-0">{children}</div>
    </div>
  )
}
