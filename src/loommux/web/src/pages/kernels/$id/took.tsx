/* 跑了多久：结束了的取 kernel 打下的两个时刻之差，还在跑的由这一侧的钟数着走；没开始的、认不出的不写。 */
import { useNow } from '@/biz/ago'
import { formatDuration, secondsBetween } from '@/biz/duration'

interface Span {
  status: string | null
  started: string | null
  finished: string | null
}

/** 单独一个件：一结束就换下它，定时器随之消失。 */
function Counting({ started }: { started: string }) {
  return formatDuration((useNow(1000) - Date.parse(started)) / 1000)
}

export function Took({ of: { status, started, finished } }: { of: Span }) {
  if (started === null) return null
  if (finished !== null) return formatDuration(secondsBetween(started, finished))
  return status === 'running' ? <Counting started={started} /> : null
}
