import type { LucideIcon } from 'lucide-react'

import { SidebarMenuButton, SidebarMenuItem } from '@/components/ui/sidebar'

import { NavIndicator } from './nav-indicator'

type Props = {
  label: string
  icon: LucideIcon
  href: string
  current?: boolean
}

/**
 * 导航项只认应用交来的地址与归属，详情页可以仍归属父项。
 * 原生链接保留复制地址、新标签页与浏览器历史；路由解释不在壳内。
 */
export function ShellNavItem({ label, icon: Icon, href, current = false }: Props) {
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        isActive={current}
        tooltip={label}
        render={<a href={href} aria-label={label} aria-current={current ? 'page' : undefined} />}
      >
        <Icon />
        <span>{label}</span>
      </SidebarMenuButton>
      {current && <NavIndicator />}
    </SidebarMenuItem>
  )
}
