/*
 * 什么算闲着：一个条件（keeper/housekeeping/selection.py 的 Filter）。清理闲置照它挑，自动回收把它存下来由守护者照着收
 * （docs/explanation/recycling.rst 的“最后操作与回收”）。哪些合条件由守护者判，页面只把条件写出来。
 */

import type { Filter } from './objects.generated'

/** 有没有会话用过这一家（selection.Group）：没有记录是没有信号，不是人走了，所以两组看的时间不同。 */
export type Group = 'declared' | 'undeclared'

/** 三项都写，不按的写 null；离开多久只对有过会话的一组，对另一组写它，守护者拒收。形状由领域类生成（selection.Filter）。 */
export type Condition = Filter

type Running = Condition['running']

export const RUNNING: readonly (readonly [Running, string])[] = [
  ['exclude', '不收'],
  ['include', '也收'],
  ['only', '只收'],
]

/** 一个时间都没写：谁都合上，刚新建的也在内。 */
export const isTimeless = ({ idle_minutes, away_minutes }: Condition) =>
  idle_minutes === null && away_minutes === null
