import type { ComponentType, ReactNode } from 'react'
import type { Task } from './use-task'

/*
 * 应用的一张表：每样业务的一件怎样叫、怎样画（hypermorph 的 docs/explanation/hosting.rst“看板：管家被看见的样子”）。
 *
 * 键是 Python 里起好的业务名（Business.name）：意图、飞行与落地记录里都带着它，名字就是契约。托管不认识任何一样业务，
 * 所以这几样只有应用说得出；表里没有的业务、没写的那一项照“不知道的不猜”画：一件只写它的编号，此刻经 <Value> 照它的
 * 形状画，一条输出写它的名字。
 */

export interface BusinessLook {
  /** 一件叫什么，从参数与此刻推出；写在编号旁边。落了地的一件在板上只有编号（落地记录不带参数），点进去才有。 */
  label?: (params: Record<string, unknown>, now: unknown) => ReactNode
  /** 在飞的那一行写什么：此刻的摘要。不给时写最后长的那条输出的末尾。 */
  summary?: (now: unknown) => ReactNode
  /** 看一件时此刻怎样画。不给时经 <Value> 照此刻的形状画。 */
  Now?: ComponentType<{ task: Task }>
  /** 各条输出叫什么：键是报告 Output 的 stream，值是给人读的名字；这里列出的照这个顺序排在前面。 */
  streams?: Record<string, string>
}

export type Businesses = Record<string, BusinessLook>
