import type { ComponentProps, CSSProperties, ReactNode } from 'react'

import { Sidebar, useSidebar } from '@/components/ui/sidebar'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet'

/** 移动抽屉由壳组合，让 Popup 的焦点入口可用，不修改进货 Sidebar 的私有组合。 */
export function SidebarFrame({
  children,
  className,
  finalFocus,
}: {
  children: ReactNode
  /**
   * 只交给桌面的 Sidebar。进货 Sidebar 的移动分支也不把 className 用在 SheetContent 上，
   * 壳给它的 .shell-sidebar 规则又只写在 md 以上（index.css），抽屉不需要它。
   */
  className?: string
  finalFocus: ComponentProps<typeof SheetContent>['finalFocus']
}) {
  const { isMobile, openMobile, setOpenMobile } = useSidebar()
  if (!isMobile)
    return (
      <Sidebar collapsible="icon" className={className}>
        {children}
      </Sidebar>
    )
  return (
    <Sheet open={openMobile} onOpenChange={setOpenMobile}>
      <SheetContent
        data-sidebar="sidebar"
        data-slot="sidebar"
        data-mobile="true"
        className="w-(--sidebar-width) bg-sidebar p-0 text-sidebar-foreground"
        style={{ '--sidebar-width': '18rem' } as CSSProperties}
        side="left"
        showCloseButton={false}
        finalFocus={finalFocus}
      >
        <SheetHeader className="sr-only">
          <SheetTitle>Sidebar</SheetTitle>
          <SheetDescription>Displays the mobile sidebar.</SheetDescription>
        </SheetHeader>
        <div className="flex h-full w-full flex-col">{children}</div>
      </SheetContent>
    </Sheet>
  )
}
