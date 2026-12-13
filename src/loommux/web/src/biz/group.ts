/*
 * 一组 kernel（docs/explanation/recycling.rst 的“一组 kernel”）：号就是组的路径，7/1 是 7 的孩子。页面只用它排序、
 * 缩进、数孩子与说出谁随谁走；哪些行合筛选、回收带走什么，都在守护者那一侧。
 */

/**
 * 按号逐节比数值：孩子紧跟在父 kernel 后面，9 排在 10 前面。按整串比时 10 会排在 9 前面，7/10 会插到 7/1 与 7/2 之间。
 * 每一节都是十进制的数：守护者只发这种号（contract/names.py 的号的写法）。
 */
export function byGroup(a: string, b: string): number {
  const left = a.split('/').map(Number)
  const right = b.split('/').map(Number)
  for (let index = 0; index < Math.min(left.length, right.length); index += 1) {
    if (left[index] !== right[index]) return left[index] - right[index]
  }
  return left.length - right.length
}

/** 在第几层：顶层是 0。 */
export const depthOf = (id: string): number => id.split('/').length - 1

/**
 * ids 里属于 id 这一组的（它的子树，不含它自己）：回收它时随之回收的那些。前缀带上 /：1 的孩子是 1/1，不是 11。
 */
export const descendantsOf = (ids: readonly string[], id: string): string[] =>
  ids.filter((other) => other.startsWith(`${id}/`))

/** 回收 ids 里的这几台时，id 随哪一台走：其中它上面的那一台。没有就是自己收自己。 */
export const carrierOf = (id: string, ids: readonly string[]): string | undefined =>
  ids.find((other) => id.startsWith(`${other}/`))
