import type { ReactNode } from 'react'

import { cn } from 'cn'

import { SidebarTrigger } from '@/components/ui/sidebar'
import { useIsMobile } from '@/hooks/use-mobile'

import { usePage } from './page-context'

/**
 * 内容列的横向边线：页头里面那一层与正文都用它，两处的内容因此落在同一条左右边线上。
 *
 * 这一栏不窄于一行：平时是页面在 meta.ts 里写的 maxWidth（缺省 56rem），行宽设得更宽时跟着行宽走，不限
 * （--app-measure 是 100%）时铺满。加的 4rem 是宽屏两侧的内边距（md:px-8）：这个上限只在内容列宽过 56rem 时起作用，
 * 那时已在 md 以上。没有这一条，正文到 52 字就撞上栏的边，行宽的滑块再往右拖，页面不再有反应。
 */
function useColumn() {
  const { maxWidth = '56rem' } = usePage()
  return {
    className: 'mx-auto w-full px-4 md:px-8',
    style: { maxWidth: `max(${maxWidth}, calc(var(--app-measure) + 4rem))` },
  }
}

/**
 * 页头：四种各用在哪、为什么放在 <main> 里，见 showhouse 的 02 号书《页头的种类》。
 * 种类由页面的 meta.ts 决定；`data-header` 把它写在 DOM 上，浏览器测试按各页的 meta.ts 核对。
 */
export function PageHeader({
  nav,
  actions,
}: {
  /** tabs 那一类：分面切换器由页面自己给，因为它要驱动页面自己的状态。 */
  nav?: ReactNode
  /** sticky-actions 那一类：页级动作。 */
  actions?: ReactNode
}) {
  const { title, header: kind } = usePage()
  const column = useColumn()
  const isMobile = useIsMobile()
  // 分面说明了这是哪一页，标题才收起来；没有分面可切时（这一页出错、要的记录找不到），标题照常显示。
  const withTabs = kind === 'tabs' && nav != null

  return (
    <header
      data-header={kind}
      className={cn(
        'h-14 shrink-0 border-b',
        /*
          吸顶时 95% 不透明加模糊：看得出底下有字，一个也读不清；再透一些，字影会拖成一层灰雾。
          plain 不吸顶，没有东西从它下面经过，用实底。
        */
        kind === 'plain' ? 'bg-background' : 'bg-background/95 sticky top-0 z-10 backdrop-blur',
      )}
    >
      {/*
        背景与分隔线留在 <header> 上，铺满内容列；横向边线在这一层。加到 <header> 自己身上时，粘顶的模糊层会跟着
        缩窄，滚动时右边露出一条没被盖住的正文。
      */}
      <div style={column.style} className={cn(column.className, 'flex h-full items-center gap-3')}>
        {/* 窄屏时侧栏是抽屉，页面上没有侧栏可点，打开它的按钮放在页头。 */}
        {isMobile && <SidebarTrigger className="-ml-1" aria-label="打开侧栏" />}

        {/* tabs 那一类的页头被分面占满，标题收进 sr-only；h1 仍在，一页一个 h1 是读屏软件的第一个路标。 */}
        <h1 className={withTabs ? 'sr-only' : 'truncate shrink-0 text-sm font-medium'}>{title}</h1>
        {/*
          分面在窄屏要能横向滚，但不能纵向滚：h-full 让它撑满头这条 56px，
          否则 overflow-x:auto 会把 overflow-y 也算成 auto，边框和焦点环会被裁掉。
        */}
        {nav && (
          <div className="flex h-full min-w-0 flex-1 items-center overflow-x-auto">{nav}</div>
        )}
        <div className="ml-auto flex items-center gap-2">{actions}</div>
      </div>
    </header>
  )
}

/** 正文：行宽与内边距。宽度不在这里改，写进 meta.ts 的 maxWidth，页头才跟得上。 */
export function PageBody({ className, children }: { className?: string; children: ReactNode }) {
  const column = useColumn()
  return (
    <article style={column.style} className={cn('measure-text py-8', column.className, className)}>
      {children}
    </article>
  )
}
