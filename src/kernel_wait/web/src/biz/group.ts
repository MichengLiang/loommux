/*
 * 一组 kernel（docs/explanation/recycling.rst 的“一组 kernel”）：身份就是组的路径，a/build 是 a 的孩子。页面只用它排序、
 * 缩进与数孩子；哪些行合筛选、回收带走什么，都在守护者那一侧。
 */

/** 按路径的段比：孩子紧跟在父 kernel 后面。按整串比时，a-x 会插到 a 与 a/b 之间（'-' 排在 '/' 前面）。 */
export function byGroup(a: string, b: string): number {
  const left = a.split('/')
  const right = b.split('/')
  for (let index = 0; index < Math.min(left.length, right.length); index += 1) {
    if (left[index] !== right[index]) return left[index] < right[index] ? -1 : 1
  }
  return left.length - right.length
}

/** 在第几层：顶层是 0。 */
export const depthOf = (name: string): number => name.split('/').length - 1

/** names 里属于 name 这一组的（它的子树，不含它自己）：回收它时随之回收的那些。 */
export const descendantsOf = (names: readonly string[], name: string): string[] =>
  names.filter((other) => other.startsWith(`${name}/`))
