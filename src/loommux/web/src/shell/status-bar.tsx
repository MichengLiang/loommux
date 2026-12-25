import { useCallback, useRef, type ReactNode } from 'react'

import { cn } from 'cn'
import type { LucideIcon } from 'lucide-react'

/**
 * 状态栏（showhouse 的 02 号书 :ref:`状态栏`）：内容列最底下的一条，交给 AppShell 的 statusBar。left 放整个应用的状态，
 * 最要紧的排最前；right 放次要的，放不下时先不画，按这一条自己的宽度判断。
 */
export function StatusBar({ left, right }: { left: ReactNode; right?: ReactNode }) {
  return (
    <footer
      aria-label="状态栏"
      data-slot="status-bar"
      className="text-muted-foreground @container shrink-0 overflow-x-clip border-t text-sm"
    >
      {/* 比页头的内边距少 0.5rem，那是每一格自己的：字与页头的标题落在同一条左边线上。 */}
      <div className="flex h-8 items-center justify-between gap-4 px-2 md:px-6">
        <div className="flex items-center gap-2">{left}</div>
        {right && <div className="hidden items-center gap-2 @3xl:flex">{right}</div>}
      </div>
    </footer>
  )
}

type Props = {
  icon: LucideIcon
  children: string
  /** 这一格会写的最长的那句话。按它留宽，字变了，旁边的格子不动。 */
  reserve: string
  /** 出错、要人留意时才写。颜色之外，图标与字也要跟着换。 */
  tone?: 'warning'
  /** 点它会怎样，字里说不出时写：鼠标悬停与读屏都念它。 */
  hint?: string
} & ({ href: string; onClick?: undefined } | { href?: undefined; onClick?: () => void })

/** 同一格从按钮换成链接时，浏览器把焦点丢回页面开头；换下来的那一刻焦点在它身上，就交给接替它的。 */
function useKeptFocus() {
  const focused = useRef(false)
  return useCallback((node: HTMLElement | null) => {
    if (!node) return
    if (focused.current) node.focus()
    return () => {
      focused.current = document.activeElement === node
    }
  }, [])
}

/** 状态栏的一格：给 href 是链接，给 onClick 是按钮，都不给只是一句话。 */
export function StatusItem({ icon: Icon, children, reserve, tone, hint, href, onClick }: Props) {
  const ref = useKeptFocus()
  const className = cn(
    'flex h-6 items-center gap-1.5 rounded-md px-2 whitespace-nowrap tabular-nums',
    tone === 'warning' && 'text-warning-foreground',
    (href ?? onClick) !== undefined && 'hover:bg-press hover:text-foreground transition-colors',
  )
  const content = (
    <>
      <Icon aria-hidden="true" className="size-4 shrink-0" />
      {/* 留宽的字写在伪元素里：它只占宽，不占行，读屏与页内查找都遇不到它。 */}
      <span
        data-reserve={reserve}
        className="text-left after:invisible after:block after:h-0 after:overflow-hidden after:content-[attr(data-reserve)]"
      >
        {children}
      </span>
    </>
  )
  const name = hint && `${children}，${hint}`
  if (href !== undefined)
    return (
      <a ref={ref} href={href} title={hint} aria-label={name} className={className}>
        {content}
      </a>
    )
  if (onClick)
    return (
      <button
        ref={ref}
        type="button"
        title={hint}
        aria-label={name}
        onClick={onClick}
        className={className}
      >
        {content}
      </button>
    )
  return <span className={className}>{content}</span>
}
