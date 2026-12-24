/* 干活多久：结束了的取 kernel 打下的两个时刻，还在跑的由这一侧的钟数着走，都不算电脑睡着的那一段；没开始的、认不出的不写。 */
import { useNow } from '@/biz/ago'
import { formatDuration, secondsWorked } from '@/biz/duration'

interface Span {
  status: string | null
  started: string | null
  finished: string | null
  /** 中间睡着的秒数；认不出是哪一格的为空，它也没有开始的时刻。 */
  asleep: number | null
}

/** 单独一个件：一结束就换下它，定时器随之消失。 */
function Counting({ started, asleep }: { started: string; asleep: number }) {
  return formatDuration(secondsWorked(started, new Date(useNow(1000)).toISOString(), asleep))
}

export function Took({ of: { status, started, finished, asleep } }: { of: Span }) {
  if (started === null) return null
  if (finished !== null) return formatDuration(secondsWorked(started, finished, asleep ?? 0))
  return status === 'running' ? <Counting started={started} asleep={asleep ?? 0} /> : null
}
