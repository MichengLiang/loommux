/*
 * 列表按什么排，写在地址的问号后面：``?sort=memory.desc``；没有写是按组排，孩子紧跟父 kernel。
 */
import type { BoardRow } from '@/biz/board'
import { byGroup } from '@/biz/group'
import { useQueryState } from '@/shell/use-hash-route'

/** 一列的读数；没有读数（进程不在了）是 null。 */
const READINGS = {
  touched: (row: BoardRow) => Date.parse(row.touched),
  memory: (row: BoardRow) => row.memory_mib,
  cpu: (row: BoardRow) => row.cpu_percent,
}

export type By = keyof typeof READINGS

export interface Sort {
  by: By
  desc: boolean
}

export type Entry = readonly [id: string, row: BoardRow]

/** 点第一下时朝哪头：最该被看见的在上。最久没动的最闲，内存与 CPU 最多的最占地方。 */
const DESCENDING: Record<By, boolean> = { touched: false, memory: true, cpu: true }

/** 地址是人能手改的：认不出的当作没有写。 */
function parse(text: string | null): Sort | null {
  const [by, direction, ...rest] = (text ?? '').split('.')
  if (!Object.hasOwn(READINGS, by) || !['asc', 'desc'].includes(direction) || rest.length > 0)
    return null
  return { by: by as By, desc: direction === 'desc' }
}

/** 没有读数的永远沉底：它不是 0。一样的按组，次序不跟着读数到达的先后跳。 */
export function compare(left: Entry, right: Entry, sort: Sort | null): number {
  const tie = byGroup(left[0], right[0])
  if (sort === null) return tie
  const a = READINGS[sort.by](left[1])
  const b = READINGS[sort.by](right[1])
  if (a === b) return tie
  if (a === null) return 1
  if (b === null) return -1
  return sort.desc ? b - a : a - b
}

export function useSort() {
  const [text, setText] = useQueryState('sort')
  const sort = parse(text)
  return {
    sort,
    /** 同一列再点就反过来；null 是回到按组。 */
    choose: (by: By | null) => {
      if (by === null) setText(null)
      else {
        const desc = sort?.by === by ? !sort.desc : DESCENDING[by]
        setText(`${by}.${desc ? 'desc' : 'asc'}`)
      }
    },
  }
}
