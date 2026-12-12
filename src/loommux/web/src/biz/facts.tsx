/*
 * 环境事实：页面最底下那一行。左边是这台机器（board.machine，每两秒一轮），右边是这个守护者（daemon 的 python、开机文件、
 * kernel 连回来的地址）。它们不进设置页：设置页是从 showhouse 拷来的壳、只做外观五项，而“这台机器与这个守护者”是这一页
 * 的内容，跟着对象走。
 */
import type { ObjectView } from '@hypermorph/view'

import { useLive } from '@/components/live/use-live'

import { fieldOf } from './view'

/**
 * machine 的取值（keeper/board.py 的 Machine）：可用与总内存（MiB）、CPU（%）。这个数是整台的占用，0–100（``Le(100)``）；
 * 多核时可以超过 100 的是表里每一行的 ``Cpu``，另一个类型，不是这一个。
 */
interface Machine {
  available_mib: number
  total_mib: number
  cpu_percent: number
}

/**
 * 内存说成人读的：够 1 GiB 就写一位小数的 GiB，不够才是 MiB。为什么不直接摆 MiB：这一行要说的是“还剩多少”，
 * 「7523 / 14936 MiB」得数位数才看得出；表里每个 kernel 的 MiB 是拿来纵向比较的，另一种读法，不跟着换算。
 */
function size(mib: number): string {
  return mib >= 1024 ? `${(mib / 1024).toFixed(1)} GiB` : `${mib} MiB`
}

/** 地址去掉协议：http:// 是给机器看的，读的人要的是哪个 host:port。 */
const shown = (url: string): string => url.replace(/^https?:\/\//, '')

/**
 * 解释器说成短的那一段：最后三级（…/.venv/bin/python）。
 *
 * 为什么不写 basename：实测这里的 python 是 /home/t103o/workbench/.venv/bin/python，basename 只有 python，
 * 而这一格前面已经写着「python」，合起来是「python python」，什么也没说。为什么不写全路径：这一行要短，
 * 全路径在悬停里；最后三级刚好把「哪个环境」与「哪个可执行文件」都留着。
 */
function interpreter(path: string): string {
  const segments = path.split('/').filter((segment) => segment !== '')
  const tail = segments.slice(-3).join('/')
  if (tail === '') return path
  return segments.length > 3 ? `…/${tail}` : tail
}

/** 这块读数还没到时是 null（第一轮还没读到）；那半截整块不画，不写“正在读”。 */
function machineOf(value: unknown): Machine | null {
  return value === null || value === undefined ? null : (value as Machine)
}

/** 这个守护者的三样；视图还没到（python 还没有）时是 null。 */
function keeperOf(
  view: ObjectView | null,
): { python: string; startup: readonly string[]; url: string | null } | null {
  const python = fieldOf(view, 'python')?.value
  if (typeof python !== 'string') return null
  const startup = fieldOf(view, 'startup')?.value
  const url = fieldOf(view, 'url')?.value
  return {
    python,
    startup: Array.isArray(startup) ? (startup as string[]) : [],
    url: typeof url === 'string' ? url : null,
  }
}

function Host({ machine }: { machine: Machine | null }) {
  if (machine === null) return null
  return (
    <span className="tabular-nums">
      可用 {size(machine.available_mib)} / {size(machine.total_mib)} · CPU{' '}
      {machine.cpu_percent.toFixed(1)}%
    </span>
  )
}

/** 这个守护者：用哪个解释器、几个开机文件、kernel 里的 Kernels 连回哪个地址（没有地址就说没有地址的后果）。 */
function Keeper({
  python,
  startup,
  url,
}: {
  python: string
  startup: readonly string[]
  url: string | null
}) {
  return (
    <span className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <span title={python}>解释器 {interpreter(python)}</span>
      {/*
        零个也写出来：读者在问“这个 kernel 里为什么没有我要的东西”时，第一个要排除的就是开机文件，
        而这一项不出现时，他分不出“零个”与“这一行不显示它”。开机文件多的时候路径全在悬停里。
      */}
      <span title={startup.length === 0 ? undefined : startup.join('\n')}>
        开机文件 {startup.length} 个
      </span>
      {url === null ? (
        <span>没有地址：kernel 里用不了 Kernels</span>
      ) : (
        <span title={url}>{shown(url)}</span>
      )}
    </span>
  )
}

export function Facts() {
  const board = useLive('board')
  const daemon = useLive('daemon')
  const machine = machineOf(board.view === null ? null : fieldOf(board.view, 'machine')?.value)
  const keeper = keeperOf(daemon.view)
  if (machine === null && keeper === null) return null
  return (
    <section aria-label="环境事实" className="border-t pt-3">
      {/*
        不是 <p>：壳的「行宽」那一档（app.css 的 `.measure-text :is(p, dd)`）会把正文里的段落卡到
        --app-measure（默认 33 字，14px 下实测 462px），于是左边这半截与右边这半截各占一行、右边空着一大片。
        那一条管的是读字的行，不是一行状态；这一行要铺满整个正文列，两端对齐。
      */}
      <div className="text-muted-foreground flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-sm">
        <Host machine={machine} />
        {keeper === null ? null : (
          <Keeper python={keeper.python} startup={keeper.startup} url={keeper.url} />
        )}
      </div>
    </section>
  )
}
