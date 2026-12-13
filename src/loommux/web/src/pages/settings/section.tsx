import type { ReactNode } from 'react'

import { SectionHeading } from '@/shell/section-heading'

/** 一组设置；id 是大纲里的那一个。 */
export function Section({
  id,
  title,
  children,
}: {
  id: string
  title: string
  children: ReactNode
}) {
  return (
    <section id={id}>
      <SectionHeading>{title}</SectionHeading>
      <div className="divide-border mt-4 divide-y rounded-xl border px-6">{children}</div>
    </section>
  )
}
