/*
 * 列表里勾着哪几台。回收带走整组，所以勾了父 kernel，它的孩子也算勾上，数在内。
 *
 * 记着是守护进程的哪一次启动时勾的：重启以后号从头发，勾过的 1 号不是新来的 1 号。收掉了的、换了搜索词看不到的不用管：
 * 前一种号不会再发给别人，后一种仍算勾着。
 */
import { useState } from 'react'

import type { BoardRows } from '@/biz/board'
import { carrierOf, descendantsOf } from '@/biz/group'

const NONE: ReadonlySet<string> = new Set()

export interface Selection {
  /** 各自去收的几台：父 kernel 勾着时，孩子随它走，不在里面。 */
  chosen: readonly string[]
  /** 一共会带走的，连同孩子。 */
  going: ReadonlySet<string>
  /** 这一台随哪一台走；没有就是它自己说了算。 */
  carrier: (id: string) => string | undefined
  toggle: (ids: readonly string[], ticking: boolean) => void
  clear: () => void
}

export function useSelection(rows: BoardRows | undefined, runtime: string | null): Selection {
  const [held, setHeld] = useState({ runtime, ids: NONE })
  const ticked = held.runtime === runtime ? held.ids : NONE
  const all = [...(rows?.keys() ?? [])]
  const here = all.filter((id) => ticked.has(id))
  const chosen = here.filter((id) => carrierOf(id, here) === undefined)
  return {
    chosen,
    going: new Set(chosen.flatMap((id) => [id, ...descendantsOf(all, id)])),
    carrier: (id) => carrierOf(id, chosen),
    toggle: (ids, ticking) => {
      const next = new Set(ticked)
      for (const id of ids) {
        if (ticking) next.add(id)
        else next.delete(id)
      }
      setHeld({ runtime, ids: next })
    },
    clear: () => setHeld({ runtime, ids: NONE }),
  }
}
