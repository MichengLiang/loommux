import type { ReactNode } from 'react'

import { SectionHeading } from '@/shell/section-heading'

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <SectionHeading>{title}</SectionHeading>
      <div className="divide-border mt-4 divide-y rounded-xl border px-6">{children}</div>
    </section>
  )
}
