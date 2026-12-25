import { Fragment, type ReactNode } from 'react'

import { cn } from 'cn'
import { X } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'

import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { Button } from '@/components/ui/button'
import { SidebarTrigger } from '@/components/ui/sidebar'
import { useIsMobile } from '@/hooks/use-mobile'

import { usePage } from './page-context'
import { PageOutline, type OutlineItem } from './page-outline'
import { climb } from './use-hash-route'

/**
 * 内容列的横向边线：页头里面那一层与正文都用它，两处的内容因此落在同一条左右边线上。靠左排，放宽的页往右伸，
 * 标题在每一页的同一个位置。
 *
 * 这一栏不窄于一行：平时是页面在 meta.ts 里写的 maxWidth（缺省 56rem），行宽设得更宽时跟着行宽走，不限
 * （--app-measure 是 100%）时铺满。加的 4rem 是宽屏两侧的内边距（md:px-8）：这个上限只在内容列宽过 56rem 时起作用，
 * 那时已在 md 以上。没有这一条，正文到 52 字就撞上栏的边，行宽的滑块再往右拖，页面不再有反应。
 * 左侧有大纲的页再加上大纲那一列（--page-outline，index.css）。
 */
function useColumn() {
  const { maxWidth = '56rem' } = usePage()
  return {
    className: 'w-full px-4 md:px-8',
    style: { maxWidth: `max(${maxWidth}, calc(var(--app-measure) + 4rem + var(--page-outline)))` },
  }
}

/**
 * 这是哪一页：顶层页只有标题，详情页的标题前面是上几级（showhouse 的 02 号书 :ref:`面包屑`）。最后一级放 h1，不用
 * BreadcrumbPage：那是一个 role="link" 的 span，读屏软件在标题里找不到它。
 */
function PageTitle() {
  const { title, trail } = usePage()
  // 顶层页的名字是定死的几个字，不让给右边的动作；详情页的名字来自地址，多长都可能。
  if (trail.length === 0) return <h1 className="shrink-0 text-sm font-medium">{title}</h1>
  return (
    <Breadcrumb aria-label="所在位置" className="min-w-0">
      <BreadcrumbList className="flex-nowrap whitespace-nowrap">
        {trail.map((crumb) => (
          <Fragment key={crumb.href}>
            <BreadcrumbItem>
              <BreadcrumbLink
                href={crumb.href}
                onClick={climb}
                className="inline-flex min-h-6 min-w-6 items-center"
              >
                {crumb.title}
              </BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
          </Fragment>
        ))}
        <BreadcrumbItem className="min-w-0">
          <h1 className="text-foreground truncate text-sm font-medium">{title}</h1>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )
}

/**
 * 页头：四种各用在哪、为什么放在 <main> 里，见 showhouse 的 02 号书 :ref:`页头的种类`。
 * 种类由页面的 meta.ts 决定；`data-header` 把它写在 DOM 上，浏览器测试按各页的 meta.ts 核对。
 */
export function PageHeader({
  title,
  nav,
  actions,
}: {
  /**
   * 页面自己画的标题那一行，替下 meta.ts 里的名字：正在看的那一样写在问号后面、路由认不出它时才给，例如一个文件的路径。
   * 里面有这一页唯一的 h1。
   */
  title?: ReactNode
  /** tabs 那一类：分面切换器由页面自己给，切到哪一面由页面记在地址里。 */
  nav?: ReactNode
  /** sticky-actions 那一类：页级动作。 */
  actions?: ReactNode
}) {
  const { header: kind } = usePage()
  const column = useColumn()
  const isMobile = useIsMobile()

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

        {title ?? <PageTitle />}
        {/*
          分面在窄屏要能横向滚，但不能纵向滚：h-full 让它撑满头这条 56px，
          否则 overflow-x:auto 会把 overflow-y 也算成 auto，边框和焦点环会被裁掉。
          放不下时只缩它：它滚得到，标题少一丝就画成省略号，所以比例写得很大。名字很长时也给它留一块。
        */}
        {nav && (
          <div className="flex h-full min-w-24 shrink-[9999] items-center overflow-x-auto">
            {nav}
          </div>
        )}
        <div className="ml-auto flex min-w-0 items-center gap-2">{actions}</div>
      </div>
    </header>
  )
}

/**
 * 正文：行宽与内边距。宽度不在这里改，写进 meta.ts 的 maxWidth，页头才跟得上。
 *
 * 给了 outline 时左侧是页内大纲，吸在页头下面，所以这一页的页头要是吸顶的那几种；各组的容器写同一个 id。放不下
 * 两列时只剩正文，按这一列自己的宽度判断：视口的断点不知道侧栏占了多少。
 */
export function PageBody({
  outline,
  className,
  children,
}: {
  outline?: readonly OutlineItem[]
  className?: string
  children: ReactNode
}) {
  const column = useColumn()
  if (!outline)
    return (
      <article
        style={column.style}
        className={cn('measure-text py-8', column.className, className)}
      >
        {children}
      </article>
    )
  return (
    <article style={column.style} className={cn('measure-text @container py-8', column.className)}>
      <div className="@3xl:grid @3xl:grid-cols-[10rem_minmax(0,1fr)] @3xl:gap-8">
        <PageOutline items={outline} className="sticky top-22 hidden self-start @3xl:block" />
        {/* 停下来时组名与大纲的第一项同高。 */}
        <div className={cn('[&_section[id]]:scroll-mt-22', className)}>{children}</div>
      </div>
    </article>
  )
}

/**
 * 选中条：列表里选中了几条，能对它们一起做的事（showhouse 的 02 号书 :ref:`选中几条一起做`）。放在 PageBody 后面；
 * 有选中的才浮出来，在内容列的底边、这一栏的中间。said 写选中了多少，例如“已选 3 条”，null 是一条都没有选。
 *
 * 它占的这一截一直在，连同正文底下的内边距，正好放得下浮出来的那一条：滚到底时最后一行不被盖住，出现与消失时
 * 整页的高度也不变。
 */
export function SelectionBar({
  said,
  onClear,
  children,
}: {
  said: string | null
  onClear: () => void
  children: ReactNode
}) {
  const column = useColumn()
  return (
    <div
      style={column.style}
      className={cn(column.className, 'pointer-events-none sticky bottom-0 z-10 mt-auto h-8')}
    >
      {/* 读屏只念已经在页面上的状态区里变了的字：跟着那一条一起出现的，它不念。 */}
      <output className="sr-only">{said}</output>
      <div className="absolute inset-x-0 bottom-4 flex justify-center">
        <AnimatePresence>
          {said !== null && (
            <motion.fieldset
              data-slot="selection-bar"
              aria-label={said}
              initial={{ opacity: 0, y: 16 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: 16 }}
              className="bg-popover pointer-events-auto flex h-12 items-center gap-2 rounded-full border pr-2.5 pl-5 shadow-lg"
            >
              <span aria-hidden="true" className="mr-2 text-sm whitespace-nowrap tabular-nums">
                {said}
              </span>
              {children}
              <Button
                variant="ghost"
                size="icon-sm"
                className="rounded-full"
                aria-label="取消选择"
                title="取消选择"
                onClick={onClear}
              >
                <X />
              </Button>
            </motion.fieldset>
          )}
        </AnimatePresence>
      </div>
    </div>
  )
}
