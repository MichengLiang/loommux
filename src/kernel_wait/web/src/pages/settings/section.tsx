import type { ReactNode } from 'react'

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="text-muted-foreground text-sm font-medium tracking-[0.12em] uppercase">
        {title}
      </h3>
      <div className="divide-border mt-4 divide-y rounded-xl border px-6">{children}</div>
    </section>
  )
}
