import type { ReactNode } from 'react'

/**
 * 一行设置。左边「名字 + 一句话说清改了会怎样」，右边控件，发丝线在行之间。
 *
 * 这是设置页唯一该有的形状：行，不是卡片；分组，不是标签页。
 * 卡片会给每一行加同等重量；标签页会把内容藏起来，连 Ctrl+F 都搜不到。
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
      {/* 改过的项留一条竖线。用户三个月后回来，系统的记忆比用户的可靠。 */}
      {changed && (
        <span
          aria-label="已修改"
          className="bg-foreground absolute top-6 -left-5 h-5 w-0.5 rounded-full"
        />
      )}
      <div className="min-w-0 flex-1">
        <div className="text-sm font-medium">{label}</div>
        <div className="text-muted-foreground mt-1 text-sm">{desc}</div>
      </div>
      <div className="w-full min-w-0 sm:w-auto sm:shrink-0">{children}</div>
    </div>
  )
}
