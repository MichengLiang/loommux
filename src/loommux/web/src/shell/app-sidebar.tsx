import {
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarHeader,
  SidebarMenu,
  useSidebar,
} from '@/components/ui/sidebar'
import { PanelLeft } from 'lucide-react'
import { motion, useTransform, type MotionStyle, type MotionValue } from 'motion/react'
import { useLayoutEffect, useRef, type ComponentProps, type ReactNode } from 'react'

import type { ShellBrand } from './contribution'
import { WIDTH_ICON, WIDTH_MIN } from './shell-prefs'
import { SidebarFrame } from './sidebar-frame'
import { ThemeToggle } from './theme-toggle'

type Props = {
  brand: ShellBrand
  navigation: ReactNode
  width: MotionValue<number>
  footer?: ReactNode
  finalFocus: ComponentProps<typeof SidebarFrame>['finalFocus']
}

function BrandRow({ brand }: { brand: ShellBrand }) {
  const { open, isMobile, toggleSidebar } = useSidebar()
  const expanded = isMobile || open
  const expandRef = useRef<HTMLButtonElement>(null)
  const collapseRef = useRef<HTMLButtonElement>(null)

  useLayoutEffect(() => {
    const previous = expanded ? expandRef.current : collapseRef.current
    if (document.activeElement === previous) {
      ;(expanded ? collapseRef.current : expandRef.current)?.focus({ preventScroll: true })
    }
  }, [expanded])

  return (
    <SidebarHeader>
      <div className="shell-brand-row relative flex h-11 items-center">
        {/* 标记始终留在同一位置；透明的展开按钮覆盖它，不替换品牌节点。 */}
        <div
          data-slot="shell-brand"
          aria-hidden="true"
          className="flex size-8 shrink-0 items-center justify-center"
        >
          {brand.mark}
        </div>
        <span className="shell-brand-name shell-sidebar-label ml-2 truncate text-sm font-semibold">
          {brand.name}
        </span>
        <button
          ref={expandRef}
          type="button"
          data-slot={expanded ? 'sidebar-expand' : 'sidebar-toggle'}
          className="shell-brand-expand absolute left-0 top-1.5 size-8 rounded-md outline-hidden"
          onClick={toggleSidebar}
          inert={expanded}
          aria-hidden={expanded}
          aria-expanded={open}
          aria-label="展开侧栏"
          title="展开侧栏（Ctrl+B）"
        />
        <button
          ref={collapseRef}
          type="button"
          data-slot={expanded ? 'sidebar-toggle' : 'sidebar-collapse'}
          className="shell-brand-collapse text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-accent-foreground absolute right-0 top-1.5 flex size-8 items-center justify-center rounded-md outline-hidden transition-colors"
          onClick={toggleSidebar}
          inert={!expanded}
          aria-hidden={!expanded}
          aria-expanded={open}
          aria-label={isMobile ? '关闭侧栏' : '收起侧栏'}
          title={isMobile ? '关闭侧栏' : '收起侧栏（Ctrl+B）'}
        >
          <PanelLeft className="size-4" />
        </button>
      </div>
    </SidebarHeader>
  )
}

export function AppSidebar({ brand, navigation, width, footer, finalFocus }: Props) {
  // 在最小展开宽度完全显现，在最小宽与图标宽的中点前退场，避免文字进入图标列。
  const fadeStart = (WIDTH_ICON + WIDTH_MIN) / 2
  const labelOpacity = useTransform(width, [fadeStart, WIDTH_MIN], [0, 1])
  const labelVisibility = useTransform(width, (px) => (px <= fadeStart ? 'hidden' : 'visible'))

  return (
    <motion.div
      className="contents"
      style={
        {
          '--shell-label-opacity': labelOpacity,
          '--shell-label-visibility': labelVisibility,
          '--shell-control-opacity': labelOpacity,
        } as MotionStyle
      }
    >
      <SidebarFrame className="shell-sidebar" finalFocus={finalFocus}>
        <BrandRow brand={brand} />
        <SidebarContent>
          {/* SidebarMenu 本身没有 landmark，导航语义由这一层提供。 */}
          <nav aria-label="主导航" className="contents">
            <SidebarGroup>
              <SidebarGroupContent>
                <SidebarMenu className="gap-0.5">{navigation}</SidebarMenu>
              </SidebarGroupContent>
            </SidebarGroup>
          </nav>
        </SidebarContent>
        <SidebarFooter>
          {footer && (
            <div
              data-slot="shell-footer"
              className="shell-sidebar-label text-muted-foreground grid gap-1 px-2 py-1 text-sm"
            >
              {footer}
            </div>
          )}
          <div className="shell-theme-row flex items-center py-1">
            <ThemeToggle />
            <span className="shell-sidebar-label text-muted-foreground ml-2 text-sm">主题</span>
          </div>
        </SidebarFooter>
      </SidebarFrame>
    </motion.div>
  )
}
