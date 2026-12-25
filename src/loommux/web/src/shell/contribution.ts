import type { ComponentType, ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'

/**
 * 页头的种类，各用在哪见 showhouse 的 02 号书 :ref:`页头的种类`。加一种时一起改：这里、page-chrome.tsx、
 * scripts/check-pages.mjs 与 e2e/header.spec.ts 的种类集合，以及书里那一节。
 */
type HeaderKind = 'plain' | 'sticky' | 'sticky-actions' | 'tabs'

/** 一个页面贡献点里"壳需要知道的部分"。页面自己不需要看到这个类型。 */
export type PageMeta = {
  /**
   * 侧栏顺序。用 10/20/30 留间隔：插一页不必给后面重编号。
   * 必须唯一，重复时 registry 在模块加载阶段抛错。
   */
  order: number
  /** 页面的名字：侧栏的导航项、页头的标题与页签标题都用它。 */
  title: string
  /** 侧栏导航项的图标，收起成图标列时只剩它。 */
  icon: LucideIcon
  /** 页头的种类。 */
  header: HeaderKind
  /**
   * 内容列最宽到多少，一个 CSS 长度；不写是 56rem。读的是一张大表、一屏日历这类横着铺开的东西时才放宽，
   * 铺满写 '100%'。页头与正文都照它，所以写在这里，不写在 PageBody 上。
   */
  maxWidth?: string
}

/** 页面目录对壳的全部承诺。slug 由 registry 从目录名填入。 */
export type PageContribution = {
  slug: string
  meta: PageMeta
  Component: ComponentType
}

/** 地址里 `$参数` 段的值，例如 `runs/$id` 上的 `{ id: 'run-8f2a' }`。 */
export type RouteParams = Readonly<Record<string, string>>

/**
 * 详情页的元数据：`$参数` 目录里的 meta.ts。它不进侧栏，用不上侧栏的顺序与图标。
 * 标题从参数得出，不等数据：数据没到、没取到时，面包屑与页签标题照样说得出是哪一条。
 */
export type DetailMeta = Omit<PageMeta, 'order' | 'icon' | 'title'> & {
  title: (params: RouteParams) => string
  /**
   * 左边留着同一级的列表，用 SplitPage 画（split.tsx）。换一条时只有右边那一栏重新挂载，列表的滚动位置与焦点都在。
   */
  split?: true
}

/** 组合根交给页头的：标题已经从参数得出，trail 是在它上面的各级与回去的地址，顶层页是空的。 */
export type CurrentPage = Pick<PageMeta, 'title' | 'header' | 'maxWidth'> & {
  trail: readonly { title: string; href: string }[]
}

/**
 * 应用是谁：名字是侧栏头的字标与页签标题的后半，标记画在字标左边、收起后画在开合按钮里。
 * 由组合根交给壳，壳不管标记的颜色与字号（showhouse 的 02 号书 :ref:`应用交给壳的事实`）。
 */
export type ShellBrand = {
  name: string
  mark: ReactNode
}
