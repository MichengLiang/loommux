import { useMemo } from 'react'
import { useDirectory } from '@/components/live/watching'
import {
  SidebarMenuItem,
  SidebarMenuSub,
  SidebarMenuSubButton,
  SidebarMenuSubItem,
  useSidebar,
} from '@/components/ui/sidebar'
import { type Opened, toggle } from '@/route'

/*
 * 宿主里开着的对象：壳侧栏的内容列表（docs/explanation/matching/inspector.rst 的“东西各放在哪里”）。它挂在“对象”
 * 那一页的下面——这些对象就是那一页要看的东西。每一项写身份与类名，同类相邻；点一下打开或关闭它的面板，打开的
 * 那几项托起，路过的按下（与侧栏当前页同一种状态语言，README「侧栏的选中与悬停」）。
 *
 * 一项是切换按钮（aria-pressed），不是链接：它改的是对象页上开着哪几块面板，地址跟着它改（route.ts）。
 * 窄屏的侧栏是抽屉，按下以后收起抽屉，读者马上看到打开的那块面板。
 */
export function ObjectDirectory({ open }: { open: readonly Opened[] }) {
  const directory = useDirectory()
  const { isMobile, setOpenMobile } = useSidebar()
  const objects = useMemo(
    () =>
      [...(directory ?? [])]
        .map(({ object_id, name }) => ({ id: object_id ?? '', name }))
        .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id)),
    [directory],
  )
  const status =
    directory === null ? '正在读宿主里的对象…' : objects.length === 0 ? '宿主里还没有对象。' : null
  return (
    <SidebarMenuItem>
      <nav aria-label="对象">
        <SidebarMenuSub>
          {status !== null && <li className="px-2 py-1 text-sm text-muted-foreground">{status}</li>}
          {objects.map(({ id, name }) => {
            const opened = open.some((item) => item.id === id)
            return (
              <SidebarMenuSubItem key={id}>
                <SidebarMenuSubButton
                  render={
                    <button
                      type="button"
                      aria-label={`${id} ${name}`}
                      aria-pressed={opened}
                      onClick={() => {
                        toggle(id)
                        if (isMobile && !opened) setOpenMobile(false)
                      }}
                    />
                  }
                  className="h-8 w-full justify-between hover:bg-press aria-pressed:bg-card aria-pressed:shadow-raise aria-pressed:hover:bg-card"
                >
                  <span className="min-w-0 truncate text-left">{id}</span>
                  <span className="shrink-0 text-xs text-muted-foreground">{name}</span>
                </SidebarMenuSubButton>
              </SidebarMenuSubItem>
            )
          })}
        </SidebarMenuSub>
      </nav>
    </SidebarMenuItem>
  )
}
