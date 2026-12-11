/*
 * kernel 们：看板，与每个 kernel 的此刻。人在这里看原文（整段，自己会滚）；Agent 读到的是哪一页，在“Agent 视角”。
 */
import { useLive } from '@/components/live/use-live'
import { LayoutGroup } from 'motion/react'
import { useState } from 'react'

import { BoardTable } from '@/biz/board-table'
import { Commands } from '@/biz/commands'
import { Facts } from '@/biz/facts'
import { matches } from '@/biz/find'
import { KernelCard } from '@/biz/kernel-card'
import { RecyclingPolicy } from '@/biz/recycling-policy'
import { useKernelNames } from '@/biz/kernel-names'
import { descendantsOf } from '@/biz/group'
import { fieldOf } from '@/biz/view'
import { PageBody, PageHeader } from '@/shell/page-chrome'

function Create() {
  const live = useLive('daemon')
  return <Commands live={live} names={['create']} />
}

function Kernels({ names, query }: { names: readonly string[] | null; query: string }) {
  /*
    表格与卡片是两份数据：表格随 board 更新，卡片随目录更新。新建一个 kernel 时，目录先变
    （新卡片出现在末尾），board 随后变（表格多一行）——那一次把下面卡片整体推下去的位移，
    发生在卡片**没有重渲染**的那一帧，Motion 看不到，于是瞬移 37px（实测 transform 一直是
    none）。在这里订阅 board，让卡片在那一帧也重渲染，位移就有动画。

    回收时方向相反：卡片先消失（目录变），下面的卡片因此重渲染并上移，一直都是平滑的；
    中间插入也一样。只有「末尾插入、由表格长高推动」这一种情况需要这一笔。
  */
  const board = useLive('board')
  if (names === null) return <p className="text-muted-foreground text-sm">正在读目录…</p>
  if (names.length === 0)
    return (
      <p className="text-muted-foreground text-sm">还没有 kernel。按“申请一个 kernel”领一个。</p>
    )
  // 描述读看板的行：与表格查的是同一份，框里同一句话收窄表格与卡片收得一样。
  const rows = fieldOf(board.view, 'kernels')?.value as
    | Record<string, { description: string } | undefined>
    | undefined
  const shown = names.filter((name) => matches(name, rows?.[name]?.description, query))
  /*
    过滤到一张不剩时这里什么都不画：为什么一张不剩，看板上那一句已经说了（“没有号或描述里带 X 的 kernel”）；在同一个屏幕里
    再说一遍是两次说同一件事。子 kernel 从全部的号里数：查找只是不画那几张卡片，回收仍然带走整组，确认框里也要说得出
    此刻不在屏幕上的孩子。
  */
  if (shown.length === 0) return null
  /*
    卡片的 layout 动画要能看见「别人被增删、我被推动」。Motion 的官方文档写着：列表里一个
    组件重渲染时，出于性能考虑，它不会去检测兄弟元素的布局变化——需要 LayoutGroup 把它们
    编成一组，谁检测到变化，全组一起动。没有这一层时，回收一张卡片时下面的会动，而新建一张
    卡片时下面的**不会**（实测：只有一帧就到位）。
  */
  return (
    <LayoutGroup>
      {shown.map((name) => (
        <KernelCard key={name} name={name} descendants={descendantsOf(names, name)} />
      ))}
    </LayoutGroup>
  )
}

export default function Page() {
  const [query, setQuery] = useState('')
  return (
    <>
      <PageHeader actions={<Create />} />
      <PageBody className="space-y-8">
        <RecyclingPolicy />
        <BoardTable query={query} onQuery={setQuery} />
        <Kernels names={useKernelNames()} query={query} />
        <Facts />
      </PageBody>
    </>
  )
}
