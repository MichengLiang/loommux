import type { ComponentType, ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'

/**
 * 页头的种类，各用在哪见 showhouse 的 02 号书《页头的种类》。加一种时一起改：这里、page-chrome.tsx、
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

/**
 * 详情页的元数据：列表页目录下 `$参数` 子目录里的 meta.ts。它不进侧栏，用不上侧栏的顺序与图标。
 * 页头只读标题与种类，所以顶层页与详情页交给页头的都是这一种。
 */
export type DetailMeta = Omit<PageMeta, 'order' | 'icon'>

/** 一个详情页：slug 是带参数的路由（`runs/$id`），owner 是它归属的顶层页，侧栏让 owner 当前。 */
export type DetailContribution = {
  slug: string
  owner: string
  meta: DetailMeta
  Component: ComponentType
}

/**
 * 应用是谁：名字是侧栏头的字标与页签标题的后半，标记画在字标左边、收起后画在开合按钮里。
 * 由组合根交给壳，壳不管标记的颜色与字号（showhouse 的 02 号书《应用交给壳的事实》）。
 */
export type ShellBrand = {
  name: string
  mark: ReactNode
}
