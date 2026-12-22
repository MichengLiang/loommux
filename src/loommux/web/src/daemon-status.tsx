/*
 * 状态栏：这一页与守护者连上没有、几台在跑、这台机器还有多少内存（docs/explanation/pages.rst 的“Kernel 列表”）。
 * 前两格的话写得短：390 宽配最大的字号时，两格最长的话也要放得下，状态栏放不下的部分是裁掉的。
 * 它在每一页都在，看板因此一直有人看着，别的页面读同一份。
 */
import { Cable, Cpu, MemoryStick, Unplug } from 'lucide-react'
import { useState } from 'react'

import { useBoard } from '@/biz/board'
import type { Machine } from '@/biz/objects.generated'
import { fieldOf } from '@/biz/view'
import { useLive } from '@/components/live/use-live'
import { useObservation } from '@/components/live/watching'
import { StatusBar, StatusItem } from '@/shell/status-bar'

/** 最左一格先答连上没有：断了的时候，另外两格都是旧的。 */
function Connection() {
  const { connection } = useObservation()
  const [met, setMet] = useState(false)
  const isOpen = connection === 'open'
  if (isOpen && !met) setMet(true)
  const broken = met && !isOpen
  return (
    <StatusItem
      icon={broken ? Unplug : Cable}
      tone={broken ? 'warning' : undefined}
      reserve="断了，正在重连"
    >
      {broken ? '断了，正在重连' : isOpen ? '已连接' : '正在连接'}
    </StatusItem>
  )
}

function Kernels() {
  const { rows } = useBoard()
  // “在跑”照看板判好的：与清理闲置里的是同一个词，监视在跑、看一眼没看完的也算。
  const running = [...(rows?.values() ?? [])].filter((row) => row.running).length
  return (
    <StatusItem icon={Cpu} reserve="99 台，99 台在跑" href="#/kernels">
      {rows === undefined
        ? 'Kernel —'
        : rows.size === 0
          ? '没有 Kernel'
          : `${rows.size} 台，${running} 台在跑`}
    </StatusItem>
  )
}

const gib = (mib: number) => (mib / 1024).toFixed(1)

function Memory() {
  // 第一轮还没有读到时是空的。
  const machine = fieldOf(useLive('board').view, 'machine')?.value as unknown as
    | Machine
    | null
    | undefined
  return (
    <StatusItem icon={MemoryStick} reserve="内存还有 999.9 GiB，共 999.9 GiB">
      {machine
        ? `内存还有 ${gib(machine.available_mib)} GiB，共 ${gib(machine.total_mib)} GiB`
        : '内存 —'}
    </StatusItem>
  )
}

export function DaemonStatus() {
  return (
    <StatusBar
      left={
        <>
          <Connection />
          <Kernels />
        </>
      }
      right={<Memory />}
    />
  )
}
