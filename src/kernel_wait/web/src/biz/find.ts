/*
 * 按名字找：看板上那个框与它下面的卡片看同一句话——找 build 要看到的是 build 那一块，不是它那一行。子串、不分大小写；
 * 只有空白的框不筛任何东西（打了几个空格不该让整张表空掉）。
 */

/** 框里的词：去掉首尾空白。显示与比较都用它，屏幕上不留那一圈看不见的空格。 */
export const word = (query: string): string => query.trim()

/** 名字里带这个词吗；没有词时每一行都算带。 */
export function matches(name: string, query: string): boolean {
  const needle = word(query).toLowerCase()
  return needle === '' || name.toLowerCase().includes(needle)
}
