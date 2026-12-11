/*
 * 一个 kernel 的此刻：状态、按钮、最近一格（In [n]、代码、原文，还能翻开这一生的历史）、监视、最近一眼、环境的话。
 * 数据全部来自这个 kernel 的活对象，与检查器看的是同一份状态。
 */
import { motion } from 'motion/react'
import { useId } from 'react'

import { useLive } from '@/components/live/use-live'

import { useNow } from './ago'
import { useBoard } from './board'
import { CellBlock } from './cell-block'
import { RecentCell } from './cell-history'
import { Commands } from './commands'
import { Notices } from './notices'
import { presenceText } from './presence'
import { RecycleButton } from './recycle-button'
import { fieldOf, said } from './view'
import { WatchList } from './watch-list'

// 回收不在这里：它带上卡片上看到的最后操作，有自己的按钮（recycle-button.tsx）。
const BUTTONS = ['interrupt', 'restart'] as const

/**
 * 这个 kernel 在哪跑：号与描述下面单独一行，长路径截断，悬停给全路径。它与描述是同一级的身份信息——两个 kernel 描述一样、
 * 一个在 /tmp、一个在仓库里，只看描述分不出。不塞进下面那一行：那里已经三项，路径又长，挤在一起谁也读不出来。
 */
function Where({ cwd }: { cwd: unknown }) {
  if (typeof cwd !== 'string') return null
  return (
    /*
      不是 <p>：壳的「行宽」那一档（app.css 的 `.measure-text :is(p, dd)`）把正文里的段落卡到 --app-measure
      （默认 33 字，14px 下实测 462px），一条路径会在半路被截断成悬停提示里的东西。那一条管的是读字的行，不是一行身份。
    */
    <div className="text-muted-foreground truncate font-mono text-sm" title={cwd}>
      {cwd}
    </div>
  )
}

/**
 * 在场：不在 kernel 对象上（它是对守护者的声明，住在在场簿），读看板上这一行，那里已经是这一家的数。没声明过的不画：
 * 没有信号，就什么都不说。
 */
function Here({ id }: { id: string }) {
  const row = useBoard().rows?.get(id)
  const now = useNow()
  const here = row === undefined ? null : presenceText(row, now)
  return here === null ? null : <span>在场：{here}</span>
}

/**
 * 号用来寻址，描述说它在做什么（docs/explanation/keeper.rst 的“号与描述”）：卡片上描述写全，长了就换行。它也是整张卡片的
 * 名字（article 的 aria-labelledby）：读屏按地标跳转时听到的是号与描述，不只是一串数字。
 */
function Title({
  id,
  headingId,
  field,
}: {
  id: string
  headingId: string
  field: ReturnType<typeof fieldOf>
}) {
  const description = field?.value
  return (
    <h2 id={headingId} className="flex min-w-0 items-baseline gap-2 text-lg font-semibold">
      <span className="font-mono tabular-nums">{id}</span>
      {typeof description === 'string' ? (
        <span className="min-w-0 wrap-anywhere">{description}</span>
      ) : null}
    </h2>
  )
}

/** descendants：这一组里的子 kernel，回收它时随之回收（docs/explanation/recycling.rst 的“一组 kernel”）。 */
export function KernelCard({ id, descendants }: { id: string; descendants: readonly string[] }) {
  const live = useLive(id)
  const headingId = useId()
  const view = live.view
  const at = (field: string) => fieldOf(view, field)
  const status = at('status')
  const pid = at('pid')?.value
  const launch = at('launch')?.value
  const cwd = at('cwd')?.value
  const error = at('error')?.value
  /*
    `layout="position"`：只解释位置变化，尺寸不参与。回收一张卡片时，下面那张是被「滑上来的」，不是一帧跳上来的；
    新建时反过来。写成 `layout`（位置与尺寸都动）时，点开「历史」或数据到达让卡片长高，整张卡会被压扁再弹回——
    实测头几帧 scaleY 0.52（16ms 时 matrix(1,0,0,0.5236,0,-67)，200ms 才回到 1），字跟着变形。内容一出现就该是
    最终大小。内容本身也不做淡入——新卡片立即到达，读者不应该等一个进场动画才看见它。
    时长与曲线不在这里写：ShellMotion 的 MotionConfig 带着 --dur-move 与那条标准曲线，
    布局动画继承它；在这里再写一遍就成了第三份。
  */
  return (
    <motion.article
      layout="position"
      aria-labelledby={headingId}
      className="bg-card space-y-5 rounded-xl border p-5"
    >
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <Title id={id} headingId={headingId} field={at('description')} />
          <Where cwd={cwd} />
          <p className="text-muted-foreground flex flex-wrap gap-x-4 text-sm">
            <span className="text-foreground">
              {status === undefined ? '正在连接' : said(status.shape, status.value)}
            </span>
            {typeof pid === 'number' ? <span>进程 {pid}</span> : null}
            {typeof launch === 'number' ? <span>第 {launch} 次拉起</span> : null}
            <Here id={id} />
          </p>
          {typeof error === 'string' ? (
            <p className="text-destructive text-sm wrap-anywhere">{error}</p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-start gap-2">
          <Commands live={live} names={BUTTONS} />
          <RecycleButton live={live} id={id} descendants={descendants} />
        </div>
      </header>
      <RecentCell
        live={live}
        slot={at('cell')}
        output={at('output')}
        launch={typeof launch === 'number' ? launch : null}
        status={status}
      />
      <WatchList field={at('watches')} />
      <CellBlock
        source={{ kind: 'live', slot: at('glance'), output: at('glance_output') }}
        glance
      />
      <Notices field={at('notices')} />
    </motion.article>
  )
}
