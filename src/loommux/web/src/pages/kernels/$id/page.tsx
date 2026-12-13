/*
 * 一台 kernel：一屏里左边是这一生的格子，右边是正在看的这一格，代码与输出对着看，最下面写一格（docs/explanation/pages.rst 的
 * “Kernel 详情：一屏里的三栏”）。
 */
import { ChevronLeft, ChevronRight } from 'lucide-react'
import type { ReactNode } from 'react'

import { useBoard } from '@/biz/board'
import type { Line } from '@/biz/kernel'
import { Button } from '@/components/ui/button'
import { useIsMobile } from '@/hooks/use-mobile'
import { PageBody, PageHeader } from '@/shell/page-chrome'
import { useParams } from '@/shell/page-context'
import { SplitPage } from '@/shell/split'
import { replaceAddress } from '@/shell/use-hash-route'

import { CellPane } from './cell-pane'
import { Compose } from './compose'
import { Actions } from './header'
import { addressOf, LATEST, type Place, usePlace } from './place'
import { Faces, Latest, SideList } from './side-list'
import { GlancePane, WatchPane } from './side-panes'
import { useContents } from './use-contents'
import { type Kernel, useKernel } from './use-kernel'

/** 是不是同一处；看一眼只有一处，不参与。 */
const same = (a: Place, b: Place) =>
  (a.face === 'cells' && b.face === 'cells' && a.number === b.number) ||
  (a.face === 'watches' && b.face === 'watches' && a.name === b.name)

/** 放不下列表时才要：换一面、前一格与后一格、回到最新。 */
function Narrow({
  kernel,
  contents,
  place,
  agent,
}: {
  kernel: Kernel
  contents: ReturnType<typeof useContents>
  place: Place
  agent: boolean
}) {
  const stops: Place[] =
    place.face === 'watches'
      ? Object.keys(kernel.watches).map((name) => ({ face: 'watches', name }))
      : contents.lines.map(({ number }) => ({ face: 'cells', number }))
  const here = place.face === 'cells' && place.number === null ? stops.at(-1) : place
  const at = stops.findIndex((stop) => here !== undefined && same(stop, here))
  const unit = place.face === 'watches' ? '个监视' : '格'
  const step = (stop: Place | undefined, label: string, icon: ReactNode) => (
    <Button
      variant="outline"
      size="sm"
      aria-label={`${label}一${unit}`}
      disabled={stop === undefined}
      onClick={() => stop !== undefined && replaceAddress(addressOf(kernel.id, stop, agent))}
    >
      {icon}
    </Button>
  )
  return (
    <div className="flex flex-wrap items-center gap-2 group-data-[split=both]/split:hidden">
      <Faces kernel={kernel} place={place} agent={agent} />
      {step(at > 0 ? stops[at - 1] : undefined, '前', <ChevronLeft />)}
      {step(at >= 0 ? stops[at + 1] : undefined, '后', <ChevronRight />)}
      <Latest kernel={kernel} contents={contents} place={place} agent={agent} />
    </div>
  )
}

/** 一格都没有时说什么：没能启动的说原因，还没就绪的说它此刻怎样。 */
const nothingYet = ({ error, status, sayStatus }: Kernel) =>
  error ?? (status === 'idle' ? '还没有格子，在下面写一格' : sayStatus)

function Pane({
  kernel,
  lines,
  place,
  agent,
}: {
  kernel: Kernel
  lines: readonly Line[]
  place: Place
  agent: boolean
}) {
  if (place.face === 'watches') return <WatchPane kernel={kernel} name={place.name} lines={lines} />
  if (place.face === 'look') return <GlancePane kernel={kernel} />
  const last = lines.at(-1)?.number ?? null
  if (place.number === null && last === null && kernel.slot === null)
    return <p className="text-muted-foreground flex-1 text-sm">{nothingYet(kernel)}</p>
  // 重启以后格子号从头数：同一个号不是那一格，手上的都不要。
  return <CellPane key={kernel.launch} kernel={kernel} place={place} last={last} agent={agent} />
}

function Present({ id }: { id: string }) {
  const kernel = useKernel(id)
  const contents = useContents(kernel)
  const { place, agent } = usePlace()
  const description = useBoard().rows?.get(id)?.description
  // 一台 kernel 靠描述认出来；手机上页头放不下它，放到正文第一行。
  const isMobile = useIsMobile()
  const about = (
    <p className="truncate text-sm" title={description}>
      {description}
    </p>
  )
  const go = (next: Place) => replaceAddress(addressOf(id, next, agent))
  const gone = kernel.live.status === 'absent' || kernel.live.status === 'closed'
  if (gone)
    return (
      <>
        <PageHeader />
        <PageBody>
          <p className="text-sm">
            {`没有 ${id} 号 kernel：它已经回收，或者守护进程重启过。`}
            <a href="#/kernels" className="ml-2 underline underline-offset-4">
              看全部 kernel
            </a>
          </p>
        </PageBody>
      </>
    )
  return (
    <>
      <PageHeader
        nav={isMobile ? undefined : about}
        actions={<Actions kernel={kernel} onRestarted={() => go(LATEST)} />}
      />
      <SplitPage
        name="cells"
        list={<SideList kernel={kernel} contents={contents} place={place} agent={agent} />}
      >
        {/* 放不下列表时壳让整页滚，这里仍锁成一屏（页头 3.5rem，上下内边距 4rem）：写一格才一直在最下面。 */}
        <div className="flex flex-col gap-4 group-data-[split=both]/split:h-full group-data-[split=one]/split:h-[calc(100svh-7.5rem)] group-data-[split=one]/split:min-h-96">
          {isMobile && about}
          <Narrow kernel={kernel} contents={contents} place={place} agent={agent} />
          <Pane kernel={kernel} lines={contents.lines} place={place} agent={agent} />
          <Compose
            id={id}
            live={kernel.live}
            onSent={(kind) => go(kind === 'submit' ? LATEST : { face: 'look' })}
          />
        </div>
      </SplitPage>
    </>
  )
}

export default function Page() {
  const { id } = useParams()
  return <Present id={id} />
}
