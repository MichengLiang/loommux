/*
 * kernel 们：看板，与每个 kernel 的此刻。人在这里看原文（整段，自己会滚）；Agent 读到的是哪一页，在“Agent 视角”。
 */
import { useLive } from '@/components/live/use-live'
import { BoardTable } from '@/biz/board-table'
import { Commands } from '@/biz/commands'
import { KernelCard } from '@/biz/kernel-card'
import { RecyclingPolicy } from '@/biz/recycling-policy'
import { useKernelNames } from '@/biz/kernel-names'
import { descendantsOf } from '@/biz/group'
import { PageBody, PageHeader } from '@/shell/page-chrome'

function Create() {
  const live = useLive('daemon')
  return <Commands live={live} names={['create']} />
}

function Kernels({ names }: { names: readonly string[] | null }) {
  if (names === null) return <p className="text-muted-foreground text-sm">正在读目录…</p>
  if (names.length === 0)
    return (
      <p className="text-muted-foreground text-sm">还没有 kernel。按“申请一个 kernel”领一个。</p>
    )
  return names.map((name) => (
    <KernelCard key={name} name={name} descendants={descendantsOf(names, name).length} />
  ))
}

export default function Page() {
  return (
    <>
      <PageHeader actions={<Create />} />
      <PageBody className="space-y-8">
        <RecyclingPolicy />
        <BoardTable />
        <Kernels names={useKernelNames()} />
      </PageBody>
    </>
  )
}
