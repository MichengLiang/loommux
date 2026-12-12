import type { ReactNode } from 'react'

import { Button } from '@/components/ui/button'

import { FooterRow } from './footer-row'

type Props = {
  label: string
  /** 快捷键，写进悬停的提示，例如 Alt+M。 */
  shortcut?: string
  icon: ReactNode
  onClick: () => void
}

/** 应用放进侧栏底部的一个操作，交给 AppShell 的 actions；与壳自己的「主题」一行同一个样子。 */
export function ShellAction({ label, shortcut, icon, onClick }: Props) {
  return (
    <FooterRow label={label}>
      <Button
        variant="ghost"
        size="icon"
        aria-label={label}
        title={shortcut ? `${label}（${shortcut}）` : label}
        onClick={onClick}
      >
        {icon}
      </Button>
    </FooterRow>
  )
}
