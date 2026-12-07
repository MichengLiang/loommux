import type { ComponentType, ReactNode } from 'react'
import type { LucideIcon } from 'lucide-react'

/** 页头等价类，视觉与语义见 page-chrome.tsx 顶部注释。 */
export type HeaderKind = 'plain' | 'sticky' | 'sticky-actions' | 'tabs'

/** 一个页面贡献点里"壳需要知道的部分"。页面自己不需要看到这个类型。 */
export type PageMeta = {
  /**
   * 侧栏顺序。用 10/20/30 留间隔：插一页不必给后面重编号。
   * 必须唯一，重复时 registry 在模块加载阶段抛错。
   */
  order: number
  zh: string
  en: string
  /** 页头右端那句话，一句话说清这一页回答什么。 */
  blurb: string
  icon: LucideIcon
  /** 页头属于哪个等价类，见 page-chrome.tsx 顶部注释。 */
  header: HeaderKind
}

/** 页面目录对壳的全部承诺。slug 由 registry 从目录名填入。 */
export type PageContribution = {
  slug: string
  meta: PageMeta
  Component: ComponentType
}

/**
 * 应用是谁：名字是侧栏头的字标与页签标题的后半，标记画在字标左边、收起后画在开合按钮里。
 * 由组合根交给壳，壳不管标记的颜色与字号（README「应用往壳里填的三样」）。
 */
export type ShellBrand = {
  name: string
  mark: ReactNode
}
