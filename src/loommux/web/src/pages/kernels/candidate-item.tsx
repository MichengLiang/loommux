/* 要回收的一台：是谁、凭什么说它闲着、连同哪几台，有了结果以后收了没有。清理闲置与列表里勾着的画同一种。 */
import type { ReactNode } from 'react'

import { ago, useNow } from '@/biz/ago'
import { sessionText } from '@/biz/presence'

import type { Candidate } from './use-recycling'

interface Props {
  candidate: Candidate
  /** 随哪一台回收。 */
  carrier?: string
  /** undefined：还没有结果。 */
  outcome: string | null | undefined
  /** 最前面的勾。 */
  children?: ReactNode
}

function Facts({
  candidate: { touched, row, along },
  carrier,
}: Pick<Props, 'candidate' | 'carrier'>) {
  const now = useNow()
  const said = [`最后操作 ${ago(touched, now)}`]
  if (row !== undefined) said.push(sessionText(row, now))
  if (row?.running) said.push(row.watching > 0 ? `${row.watching} 个监视在跑` : '正在执行')
  if (carrier !== undefined) said.push(`随 ${carrier} 一起回收`)
  else if (along.length > 0) said.push(`连同 ${along.join('、')}`)
  return <div className="text-muted-foreground wrap-anywhere tabular-nums">{said.join(' · ')}</div>
}

export function CandidateItem({ candidate, carrier, outcome, children }: Props) {
  const { id, row } = candidate
  const description = row?.description ?? ''
  return (
    <li className="flex items-start gap-3 px-3 py-2">
      {children}
      <div className="min-w-0 flex-1 text-sm">
        <div className="truncate" title={description}>
          <span className="text-muted-foreground mr-1 font-mono tabular-nums">{id}</span>{' '}
          {description}
        </div>
        <Facts candidate={candidate} carrier={carrier} />
        {outcome && <div className="text-destructive-foreground wrap-anywhere">{outcome}</div>}
      </div>
      {outcome !== undefined && (
        <span className="shrink-0 text-sm">{outcome === null ? '已回收' : '没有收'}</span>
      )}
    </li>
  )
}
