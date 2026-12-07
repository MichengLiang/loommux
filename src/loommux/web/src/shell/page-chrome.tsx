import type { ReactNode } from 'react'

import { cn } from 'cn'

import { SidebarTrigger } from '@/components/ui/sidebar'
import { useIsMobile } from '@/hooks/use-mobile'

import type { HeaderKind } from './contribution'
import { usePage } from './page-context'

/**
 * 页头是一个槽，不是一个样式。
 *
 * 一个工作台的页头至少能分成四类，各自替读者回答不同的问题：
 *
 *   plain          短页面。你不需要一直知道自己在哪，标题跟着内容滚走。
 *   sticky         长文档。滚到一半抬头看一眼，就知道这是哪一页。
 *   sticky-actions 列表页。页级动作改变的是这一页的内容，所以它必须在这一页头上。
 *   tabs           多面页。页头本身就是这一页的分面切换器。
 *
 * 五页共用同一种页头时，读者看不出壳支持哪几类——等价类没有被展示出来，
 * 就等于没有被支持。所以每一类都由一个真实页面代表，`data-header` 把这个类
 * 写在 DOM 上，e2e 拿它核对 README 里那张表。
 *
 * 页头在 <main> 里面，不是 body 直属。这不是疏忽：放进 main 之后它就不再映射
 * 成 banner landmark——工作台的页头是当前视图的标题，不是整站的信头。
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
  const { zh, en, blurb, header } = usePage()
  const kind: HeaderKind = header
  const isMobile = useIsMobile()
  const withTabs = kind === 'tabs'

  return (
    <header
      data-header={kind}
      className={cn(
        'h-14 shrink-0 border-b',
        /*
          吸顶时半透明 + 模糊：底下的正文要还能看出「下面有字」，但一个也读不清。
          80% 与 90% 两档都试过，字影会拖成一层灰雾；90% 正好。
          plain 不收顶，就不需要这层——没有东西会从它下面经过。
        */
        kind === 'plain' ? 'bg-background' : 'bg-background/95 sticky top-0 z-10 backdrop-blur',
      )}
    >
      {/*
        背景与分隔线留在 <header> 上，全出血；横向边线在这一层。
        max-w 与 padding 和 PageBody 逐字相同，页头内容因此与正文落在同一条左右边线上。
        那条边线不能加到 <header> 自己身上：粘顶的模糊层会跟着缩到 56rem，滚动时右边
        露出一条没被盖住的正文（见 PageBody 的注释）。
      */}
      <div className="mx-auto flex h-full w-full max-w-[max(56rem,calc(var(--app-measure)_+_4rem))] items-center gap-3 px-4 md:px-8">
        {/*
          窄屏时侧栏是抽屉，页面上没有那块面可点，触发器只能落在这里。
          对象不在场，才另找门口。
        */}
        {isMobile && <SidebarTrigger className="-ml-1" aria-label="打开侧栏" />}

        {/*
          tabs 那一类把标题收进 sr-only：页头已经被分面占满，再摆一个大标题
          会挤掉真正要点的东西。但 h1 不能没有——一页一个 h1 是读屏软件的
          第一个路标。
        */}
        <h1 className={withTabs ? 'sr-only' : 'truncate shrink-0 text-sm font-medium'}>{zh}</h1>
        {!withTabs && (
          <span className="text-muted-foreground truncate font-mono text-xs">{en}</span>
        )}
        {/*
          分面在窄屏要能横向滚，但不能纵向滚：h-full 让它撑满头这条 56px，
          否则 overflow-x:auto 会把 overflow-y 也算成 auto，边框和焦点环会被裁掉。
        */}
        {nav && (
          <div className="flex h-full min-w-0 flex-1 items-center overflow-x-auto">{nav}</div>
        )}
        <div className="ml-auto flex items-center gap-2">
          {/*
            lg 而不是 sm：768 到 1024 之间侧栏占着整整一列，页头剩下的宽度放不下
            「标题 + 英文名 + 这句说明 + 页级动作」。说明是帮助语，先让位给标题与动作。
          */}
          <span className="text-muted-foreground hidden truncate text-sm lg:inline">{blurb}</span>
          {actions}
        </div>
      </div>
    </header>
  )
}

/**
 * 内容列：正文的宽度、行宽与内边距。
 *
 * 它和页头是两个组件，但共用同一组横向边线：PageHeader 的内层容器与这里的
 * max-w、padding 逐字相同，页头的内容因此和正文落在同一条左右边线上。
 *
 * 边线必须在页头内部那一层，不能在 <header> 自己身上：header 还要负责全出血的
 * 背景与分隔线（粘顶时是那条 backdrop-blur 的模糊层）。把 max-w 加到 header 上，
 * 模糊层就只有 56rem 宽，滚动时右边露出一条没被盖住的正文。
 *
 * 这一栏不窄于一行：平时 56rem，行宽设得更宽时跟着行宽走，不限（--app-measure 是 100%）时铺满。
 * 加的 4rem 是宽屏两侧的内边距（md:px-8）：这个上限只在内容列宽过 56rem 时起作用，那时已在 md 以上。
 * 没有这一条，正文到 52 字就撞上栏的边，行宽的滑块再往右拖，页面不再有反应（W10）。
 */
export function PageBody({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <article
      className={cn(
        'measure-text mx-auto w-full max-w-[max(56rem,calc(var(--app-measure)_+_4rem))] px-4 py-8 md:px-8',
        className,
      )}
    >
      {children}
    </article>
  )
}
