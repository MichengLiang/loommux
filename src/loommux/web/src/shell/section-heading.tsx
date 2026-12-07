import type { ReactNode } from 'react'

/**
 * 分组标题：把小节分开的那一行字。
 *
 * 它是一处，不是七处。同一串类原先散在设置页、示例区、总览、搭配与模板里，只改其中一处
 * 会让同一个视觉在不同页面上分叉——读者看到的「小节标题」会变成两种字号或两种间距，
 * 而没有任何一页能解释为什么。
 *
 * 没有 `uppercase` 与字距：那套排版是从英文的小标签搬来的。`uppercase` 对汉字无效，
 * `tracking-[0.12em]` 只会把两个汉字拉开成「外 观」。层级靠 `--muted-foreground` 与
 * 正文的 `--foreground` 区分，不靠字距。
 */
export function SectionHeading({ children }: { children: ReactNode }) {
  return (
    <h3 data-slot="section-heading" className="text-muted-foreground text-sm font-medium">
      {children}
    </h3>
  )
}
