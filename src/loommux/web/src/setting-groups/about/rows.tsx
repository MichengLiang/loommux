/* 这个守护者：kernel 用哪个解释器、哪一份代码、开机时执行什么、连回哪里。 */
import type { DaemonState } from '@/biz/objects.generated'
import { fieldOf } from '@/biz/view'
import { useLive } from '@/components/live/use-live'
import { Skeleton } from '@/components/ui/skeleton'
import { Row } from '@/pages/settings/row'

/** 可以选中复制；一项一行。 */
function Fact({ children }: { children: string }) {
  return <code className="block font-mono text-sm break-all">{children}</code>
}

export default function Rows() {
  const { view } = useLive('daemon')
  if (view === null) return <Skeleton className="my-5 h-52 rounded-lg" />
  const value = <Name extends keyof DaemonState>(name: Name) =>
    fieldOf(view, name)?.value as unknown as DaemonState[Name]
  const startup = value('startup')
  const url = value('url')
  return (
    <>
      <Row label="解释器" desc="每台 Kernel 都用它启动">
        <Fact>{value('python')}</Fact>
      </Row>
      <Row
        label="代码"
        desc="每台 Kernel 启动与重启时用这一份：守护者启动时留下的，换过就写着什么时候换的"
      >
        <Fact>{value('code')}</Fact>
      </Row>
      <Row label="开机文件" desc="每台 Kernel 启动与重启时依次执行">
        {startup.length === 0 ? (
          <span className="block text-sm">没有</span>
        ) : (
          startup.map((path) => <Fact key={path}>{path}</Fact>)
        )}
      </Row>
      <Row label="地址" desc="Kernel 里的 Kernels 连回这里">
        {url === null ? (
          <span className="block text-sm">没有，Kernel 里用不了 Kernels</span>
        ) : (
          <Fact>{url}</Fact>
        )}
      </Row>
    </>
  )
}
