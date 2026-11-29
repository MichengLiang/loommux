/*
 * 槽位上那个格子号属于这一生吗。
 *
 * 为什么非要问：restart 只清票号与格子号的对照，不清槽位（kernel.py 的 restart 改 status 与 launch，cell 留着），所以重启
 * 以后槽位上挂着的是上一生的格子。历史面板的索引由槽位上的号推出，照着画就会把上一生的 In[3] 写成本次的 In[1]–In[3]，
 * 点开才一格一格地说“这一生没有”。问一次 history(n, n)（一格，实测几十字节）就把这一整类撒谎换掉。
 *
 * 答回来的一格顺手进缓存。这一句原先写成“不必再取”，像在说它当刻就能被读到：当刻它正是 latest，点它只是回到此刻，
 * 不读缓存。读得到是后来的事——下一格进槽位，这个号成了可点的“从前的号”，那时点它才少一次往返。那一次预取由
 * e2e/history.spec.ts 的一条用例钉着，删掉它会在那里看见代价。
 *
 * 答案只有三种：还没答回来、答回来而槽位上这个号在这一生、答回来而它只属于上一生。面板要说的每一句话都从这一个三态
 * 读出来，不再各自推一遍——“哪一生、哪个号、在不在”原先是 launch / latest / present 三个字段，同一个身份三种写法。
 *
 * 被拒（kernel 正在重启、正在回收）时不作声：重试由快照推动，这期间卡片本身写着它在重启，不是没有说法。
 */
import { useEffect, useRef, useState } from 'react'

import type { Live } from '@/components/live/use-live'

import type { Entry } from './kernel'

/** 槽位上那个号属于哪一生：三种，只有三种。 */
type Fate = 'unknown' | 'this-life' | 'previous-life'

/** 那一次探测的回答：这一次拉起里，槽位上这个号在不在。 */
interface Probe {
  /** 问的是哪个号：`${launch}:${slotNumber}`，哪一生与哪个号都在这一个键里。 */
  key: string
  present: boolean
  /** 第几次问。刷新会让它往前走，旧答案在下一个回来之前一直作数（免得索引闪一下旧号）。 */
  round: number
}

interface Asked {
  live: Live
  launch: number | null
  /** 槽位上的格子号；那一格还没有号（排队、中止）时是 null，也就没有什么可问。 */
  slotNumber: number | null
  /** 面板翻开着才问：没人在看的时候不问。 */
  open: boolean
  /** 答回来的一格顺手进缓存；它后来不再是 latest，变成“从前的号”，点它时才读得到。 */
  remember: (number: number, entry: Entry | null) => void
}

export interface Probed {
  /** 槽位上那个号属于哪一生；`unknown` 是还没答回来。 */
  fate: Fate
  /** 再问一次。 */
  ask: () => void
}

export function useProbe({ live, launch, slotNumber, open, remember }: Asked): Probed {
  const [probe, setProbe] = useState<Probe | null>(null)
  const [round, setRound] = useState(0)
  /** 正在问的是哪一对（这一生, 号）：同一次探测不因为重渲染问两遍。 */
  const asking = useRef<string | null>(null)
  const command = live.view?.commands.find((candidate) => candidate.name === 'history')
  const { invoke } = live
  const version = live.version

  const key = slotNumber === null ? null : `${launch}:${slotNumber}`
  /** 问过这个号，答案还在（刷新以后也算数，直到下一个答案回来）。 */
  const answered = probe !== null && probe.key === key
  /** 这个答案是这一轮的：不是就再问一次。 */
  const fresh = answered && probe.round === round
  useEffect(() => {
    if (!open || slotNumber === null || key === null || command === undefined) return
    if (fresh || asking.current === key) return
    asking.current = key
    void (async () => {
      const outcome = await invoke(command, { first: slotNumber, last: slotNumber })
      asking.current = null
      if (!outcome.ok) return
      const entries = outcome.value as Entry[]
      setProbe({ key, present: entries[0] !== undefined, round })
      if (entries[0] !== undefined) remember(slotNumber, entries[0])
    })()
  }, [
    open,
    key,
    fresh,
    command,
    invoke,
    // 守卫拒了这次探测（kernel 正在重启、正在回收）时上面那半句什么都不写；快照往下走一步，这一格才有下一次机会。
    // version 就是这个推力的来源，它只在这里出现，不要当成用不上的依赖删掉。
    version,
    slotNumber,
    round,
    remember,
  ])

  /** 答回来了才好说属于哪一生：`probe` 与此刻问的这个号对不上，就还是不知道。 */
  const fate: Fate =
    probe === null || probe.key !== key ? 'unknown' : probe.present ? 'this-life' : 'previous-life'
  return { fate, ask: () => setRound((current) => current + 1) }
}
