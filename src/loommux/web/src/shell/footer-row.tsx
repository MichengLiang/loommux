import type { ReactNode } from 'react'

/** 侧栏底部的一行：一个图标按钮与它的名字。外层是 label，点名字与点图标一样。 */
export function FooterRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="shell-theme-row group flex cursor-pointer items-center py-1">
      {children}
      <span className="shell-sidebar-label text-muted-foreground group-hover:text-foreground ml-2 text-sm transition-colors">
        {label}
      </span>
    </label>
  )
}
