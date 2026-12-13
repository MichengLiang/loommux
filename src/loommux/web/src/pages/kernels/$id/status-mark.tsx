/* 一格成没成：颜色让眼睛先把同一类挑出来，图标与字再说清是哪一种（showhouse 的 02 号书《颜色令牌》）。 */
import {
  Ban,
  Check,
  CircleDashed,
  LoaderCircle,
  type LucideIcon,
  TriangleAlert,
  X,
} from 'lucide-react'

const MARKS: Record<string, { icon: LucideIcon; tone: string; spin?: true }> = {
  queued: { icon: CircleDashed, tone: 'text-muted-foreground' },
  running: { icon: LoaderCircle, tone: 'text-info-foreground', spin: true },
  ok: { icon: Check, tone: 'text-success-foreground' },
  error: { icon: X, tone: 'text-destructive-foreground' },
  aborted: { icon: Ban, tone: 'text-muted-foreground' },
  cancelled: { icon: Ban, tone: 'text-muted-foreground' },
  lost: { icon: TriangleAlert, tone: 'text-warning-foreground' },
}

/** status 为 null（一格里再执行的一格，认不出票号）时只占着位置。words 是它的说法；bare 时只画图标，字留给读屏。 */
export function StatusMark({
  status,
  words,
  bare = false,
}: {
  status: string | null
  words: string
  bare?: boolean
}) {
  const mark = status === null ? undefined : MARKS[status]
  if (mark === undefined) return <span className="size-4 shrink-0" />
  const { icon: Icon, tone, spin } = mark
  return (
    <span className={`flex shrink-0 items-center gap-1 ${tone}`}>
      <Icon
        aria-hidden="true"
        className={`size-4 shrink-0 ${spin ? 'motion-safe:animate-spin' : ''}`}
      />
      <span className={bare ? 'sr-only' : undefined}>{words}</span>
    </span>
  )
}
