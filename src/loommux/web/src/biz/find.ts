/*
 * 按号与描述找：看板上那个框与它下面的卡片看同一句话——找“跑测试”要看到的是那一块，不是它那一行。人记得的多半是这台在做
 * 什么，Agent 交来的多半是号，两样都认（docs/explanation/recycling.rst 的“看板：守护者去问，大家来看”）。
 *
 * 两样认法不同。描述按子串、不分大小写：人记得的是其中几个字。号按节：词就是这个号，或是它的祖先（找 7 得到 7 与它整组）。
 * 号是拿来寻址的，拿着 1 来找的人要的是 1 号那一组，按子串 1 会把 10、21、2/1 都带出来。
 * 只有空白的框不筛任何东西（打了几个空格不该让整张表空掉）。描述还没到（看板比目录晚一步）时只认号。
 */

/** 框里的词：去掉首尾空白。显示与比较都用它，屏幕上不留那一圈看不见的空格。 */
export const word = (query: string): string => query.trim()

/** 这一台合不合这个词：号是它或在它那一组里，或描述里带它；没有词时每一行都合。 */
export function matches(kernel: string, description: string | undefined, query: string): boolean {
  const needle = word(query)
  if (needle === '') return true
  if (kernel === needle || kernel.startsWith(`${needle}/`)) return true
  return description?.toLowerCase().includes(needle.toLowerCase()) ?? false
}
