/*
 * 一台 kernel：一屏里左边是这一生的格子，右边是正在看的这一格，代码与输出对着看，最下面写一格（docs/explanation/pages.rst 的
 * “Kernel 详情：一屏里的三栏”）。
 */
import { useBoard } from '@/biz/board'
import { useIsMobile } from '@/hooks/use-mobile'
import { PageBody, PageHeader } from '@/shell/page-chrome'
import { useParams } from '@/shell/page-context'
import { SplitPage, SplitPager } from '@/shell/split'
import { replaceAddress } from '@/shell/use-hash-route'

import { CellPane } from './cell-pane'
import { Compose } from './compose'
import { Actions } from './header'
import { addressOf, LATEST, type Place, usePlace } from './place'
import { Faces, Latest, SideList } from './side-list'
import { GlancePane, WatchPane } from './side-panes'
import { type Contents, useContents } from './use-contents'
import { type Kernel, useKernel } from './use-kernel'

/** 这一面的各条与正在看的那一条，交给壳的前后条；看一眼只有最近一次，不在里面，前后条就不画。 */
function neighbours(kernel: Kernel, { lines }: Contents, place: Place, agent: boolean) {
  const at = (to: Place) => addressOf(kernel.id, to, agent)
  if (place.face === 'watches')
    return {
      label: '前后各个监视',
      previous: '前一个',
      next: '后一个',
      current: place.name,
      rows: Object.keys(kernel.watches).map((name) => ({
        id: name,
        href: at({ face: 'watches', name }),
      })),
    }
  const number = place.face === 'cells' ? (place.number ?? lines.at(-1)?.number) : undefined
  return {
    label: '前后各格',
    previous: '前一格',
    next: '后一格',
    current: String(number),
    rows: lines.map((line) => ({
      id: String(line.number),
      href: at({ face: 'cells', number: line.number }),
    })),
  }
}

/** 放不下列表时代替它的：换一面、前一格与后一格、回到最新。 */
function Narrow({
  kernel,
  contents,
  place,
  agent,
}: {
  kernel: Kernel
  contents: Contents
  place: Place
  agent: boolean
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Faces kernel={kernel} place={place} agent={agent} />
      {/* 留够两样的宽，放不下就整行换下去；“最新”靠右：没有前后条时它也不往左挪。 */}
      <div className="flex min-w-72 flex-1 flex-wrap items-center gap-2">
        <SplitPager {...neighbours(kernel, contents, place, agent)} />
        <Latest
          key={kernel.era}
          kernel={kernel}
          contents={contents}
          place={place}
          agent={agent}
          className="ml-auto"
        />
      </div>
    </div>
  )
}

/** 一格都没有时说什么：没能启动的说原因，还没就绪的说它此刻怎样。 */
const nothingYet = ({ error, status, sayStatus }: Kernel) =>
  error ?? (status === 'idle' ? '还没有格子，在下面写一格' : sayStatus)

function Pane({
  kernel,
  contents: { lines, last },
  place,
  agent,
}: {
  kernel: Kernel
  contents: Contents
  place: Place
  agent: boolean
}) {
  if (place.face === 'watches') return <WatchPane kernel={kernel} name={place.name} lines={lines} />
  if (place.face === 'look') return <GlancePane kernel={kernel} />
  if (place.number === null && !last && kernel.slot === null)
    return <p className="text-muted-foreground flex-1 text-sm">{nothingYet(kernel)}</p>
  // 重启以后格子号从头数：同一个号不是那一格，手上的都不要。
  return <CellPane key={kernel.era} kernel={kernel} place={place} last={last} agent={agent} />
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
        // 写一格一直在最下面，放不下列表时也是。
        pinned
        list={<SideList kernel={kernel} contents={contents} place={place} agent={agent} />}
        pager={
          <div className="space-y-4">
            {isMobile && about}
            <Narrow kernel={kernel} contents={contents} place={place} agent={agent} />
          </div>
        }
      >
        <div className="flex h-full flex-col gap-4">
          <Pane kernel={kernel} contents={contents} place={place} agent={agent} />
          <Compose
            kernel={kernel}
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
