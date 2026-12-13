/*
 * 页头一行：这台 kernel 此刻的样子，与能对它做的几件事。重启与回收撤不回来，收在“更多”里，按下先确认；工作目录、进程号这些要找的时候
 * 才找的，写在那里的顶上。
 */
import { Ellipsis, RotateCcw, Square, Trash2 } from 'lucide-react'
import { Fragment, type ReactNode, useState } from 'react'

import { moment } from '@/biz/ago'
import { useBoard } from '@/biz/board'
import { descendantsOf } from '@/biz/group'
import { useKernelIds } from '@/biz/kernel-ids'
import { KernelStatus } from '@/biz/kernel-status'
import { cpuText, memoryText } from '@/biz/readings'
import { recycleSeen } from '@/biz/recycle'
import { fieldOf } from '@/biz/view'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'

import { commandOf, type Kernel } from './use-kernel'

/** 状态、内存、CPU 各占定宽：数字在跳，旁边的按钮不动。窄的时候先收起读数。 */
function Facts({ kernel: { id, status, sayStatus, error } }: { kernel: Kernel }) {
  const row = useBoard().rows?.get(id)
  return (
    <div className="text-muted-foreground flex shrink-0 items-center gap-3 text-sm tabular-nums">
      <span title={error ?? undefined} className="flex min-w-16 justify-end">
        <KernelStatus status={status}>{sayStatus}</KernelStatus>
      </span>
      <span className="hidden min-w-18 text-right lg:inline" title="内存">
        {memoryText(row?.memory_mib)}
      </span>
      <span className="hidden min-w-14 text-right lg:inline" title="CPU">
        {cpuText(row?.cpu_percent)}
      </span>
    </div>
  )
}

/** 确认一件撤不回来的事：等它有了结果才关，没成时原话写在这里。 */
function Confirm({
  title,
  action,
  open,
  onClose,
  onConfirm,
  children,
}: {
  title: string
  action: string
  open: boolean
  onClose: () => void
  /** 成了交回 null，没成交回为什么。 */
  onConfirm: () => Promise<string | null>
  children: ReactNode
}) {
  const [failure, setFailure] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const close = () => {
    setFailure(null)
    onClose()
  }
  const confirm = async () => {
    setBusy(true)
    const said = await onConfirm()
    setBusy(false)
    if (said === null) close()
    else setFailure(said)
  }
  return (
    <AlertDialog open={open} onOpenChange={(next) => !next && !busy && close()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription render={<div />} className="space-y-2 wrap-anywhere">
            {children}
          </AlertDialogDescription>
          {failure !== null && (
            <p role="alert" className="text-destructive-foreground text-sm">
              {failure}
            </p>
          )}
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>取消</AlertDialogCancel>
          {/* 不用 disabled：按下去的那一刻它就失去焦点，被拒以后键盘要从页面开头走回来。 */}
          <Button
            variant="destructive"
            aria-disabled={busy || undefined}
            onClick={() => !busy && void confirm()}
          >
            {action}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

function Restart({ kernel: { id, live }, open, onClose, onRestarted }: Asked & After) {
  const command = commandOf(live, 'restart')
  return (
    <Confirm
      title={`重启 ${id}？`}
      action="重启"
      open={open}
      onClose={onClose}
      onConfirm={async () => {
        if (command === undefined) return '此刻连不上它'
        const outcome = await live.invoke(command)
        if (!outcome.ok) return outcome.message
        onRestarted()
        return null
      }}
    >
      <p>变量、监视与这一生的全部格子都会丢掉，它起的进程一起结束，开机文件重新执行。</p>
    </Confirm>
  )
}

/**
 * 带上打开确认那一刻看到的最后操作：之后有人用过它，kernel 拒绝（docs/explanation/recycling.rst 的“最后操作与回收”）。被拒以后换成
 * 此刻的最后操作，写在眼前，再按一次才收。
 */
function Recycle({
  kernel: { id },
  open,
  onClose,
  seen,
  onRefused,
}: Asked & { seen: string; onRefused: () => void }) {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const along = descendantsOf(useKernelIds() ?? [], id)
  return (
    <Confirm
      title={`回收 ${id}？`}
      action="回收"
      open={open}
      onClose={onClose}
      onConfirm={async () => {
        const refused = await recycleSeen(id, seen, { caller, baseUrl })
        if (refused !== null) onRefused()
        return refused
      }}
    >
      <p>进程停下，变量、格子与它起的进程都没有了，撤不回来。</p>
      <p>{`你看到的最后操作是 ${moment(seen)}；那以后有人用过它，就不收。`}</p>
      {along.length > 0 && <p>{`连同 ${along.length} 个子 kernel：${along.join('、')}`}</p>}
    </Confirm>
  )
}

interface Asked {
  kernel: Kernel
  open: boolean
  onClose: () => void
}

interface After {
  onRestarted: () => void
}

/** 要找的时候才找的几样，写全：工作目录多长都折行，拖着选得中。还没有的（没启动好、没能启动）不写。 */
function About({ live: { view } }: Kernel) {
  const facts = [
    ['工作目录', 'cwd'],
    ['进程号', 'pid'],
    ['第几次拉起', 'launch'],
    ['Python', 'python'],
    ['IPython', 'ipython'],
  ].flatMap(([label, name]) => {
    const value = fieldOf(view, name)?.value
    return value === null || value === undefined ? [] : [{ label, value: String(value) }]
  })
  return (
    <DropdownMenuGroup
      aria-label="这台 Kernel"
      className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 px-1.5 py-1 text-sm select-text"
    >
      {facts.map(({ label, value }) => (
        <Fragment key={label}>
          <span className="text-muted-foreground">{label}</span>
          <span className="font-mono break-all">{value}</span>
        </Fragment>
      ))}
    </DropdownMenuGroup>
  )
}

function More({ kernel, onRestarted }: { kernel: Kernel } & After) {
  const [asking, setAsking] = useState<'restart' | 'recycle' | null>(null)
  const [seen, setSeen] = useState('')
  const touched = fieldOf(kernel.live.view, 'touched')?.value
  const can = (name: string) => commandOf(kernel.live, name)?.available === true
  const close = () => setAsking(null)
  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="ghost" size="icon-sm" aria-label="更多" />}>
          <Ellipsis />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-96 max-w-[calc(100vw-2rem)]">
          <About {...kernel} />
          <DropdownMenuSeparator />
          <DropdownMenuItem disabled={!can('restart')} onClick={() => setAsking('restart')}>
            <RotateCcw />
            重启…
          </DropdownMenuItem>
          <DropdownMenuItem
            variant="destructive"
            disabled={!can('recycle') || typeof touched !== 'string'}
            onClick={() => {
              setSeen(String(touched))
              setAsking('recycle')
            }}
          >
            <Trash2 />
            回收…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Restart
        kernel={kernel}
        open={asking === 'restart'}
        onClose={close}
        onRestarted={onRestarted}
      />
      {seen !== '' && (
        <Recycle
          kernel={kernel}
          open={asking === 'recycle'}
          onClose={close}
          seen={seen}
          onRefused={() => setSeen(String(touched))}
        />
      )}
    </>
  )
}

export function Actions({ kernel, onRestarted }: { kernel: Kernel; onRestarted: () => void }) {
  const { live } = kernel
  const interrupt = commandOf(live, 'interrupt')
  const available = interrupt?.available ?? false
  return (
    <>
      <Facts kernel={kernel} />
      <Button
        variant="outline"
        size="sm"
        title={interrupt?.unavailable ?? '像 Ctrl+C，只停前台这一格'}
        aria-disabled={available ? undefined : true}
        onClick={() => interrupt !== undefined && available && void live.invoke(interrupt)}
      >
        <Square data-icon="inline-start" />
        中断
      </Button>
      <More kernel={kernel} onRestarted={onRestarted} />
    </>
  )
}
