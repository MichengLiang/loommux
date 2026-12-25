import type { ReactNode } from 'react'

import { cn } from 'cn'

/**
 * 一行设置：左边名字与一句改了会怎样，右边控件。设置页为什么是一项一行、按小标题分组，
 * 见 showhouse 的 02 号书 :ref:`设置页的形状`。旋钮与应用自己的设置都用它。
 */
export function Row({
  label,
  desc,
  problem,
  changed = false,
  setting,
  kind,
  small = false,
  children,
}: {
  label: string
  desc: ReactNode
  /** 没有存下这类要人知道的事，写在说明的位置上。 */
  problem?: string | null
  /** 与默认值不同。只有旋钮有默认值可比。 */
  changed?: boolean
  /** 这一行是哪个旋钮、哪一种：e2e 按行认旋钮，不按控件的长相。应用自己的设置不写。 */
  setting?: string
  kind?: string
  /** 控件很小（开关），窄屏也留在右边，不换到下一行。 */
  small?: boolean
  children: ReactNode
}) {
  return (
    <div
      data-setting={setting}
      data-kind={kind}
      className={cn(
        'relative flex items-start justify-between gap-x-8 gap-y-3 py-5',
        !small && 'flex-wrap',
      )}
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
        {/* 两句叠在同一格里，高的那句撑着：窄屏的说明折成两行，换成一行的话，下面几行也不挪。 */}
        <div className="mt-1 grid text-sm *:col-start-1 *:row-start-1">
          <div className={cn('text-muted-foreground', problem && 'invisible')}>{desc}</div>
          {problem && (
            <div role="alert" className="text-destructive">
              {problem}
            </div>
          )}
        </div>
      </div>
      <div className={small ? 'shrink-0' : 'w-full min-w-0 sm:w-auto sm:shrink-0'}>{children}</div>
    </div>
  )
}
