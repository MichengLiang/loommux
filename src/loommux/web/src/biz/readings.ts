/* 一台 kernel 的两个读数怎样写；进程不在了就没有读数，写成一横。列表与详情页的页头是同一种写法。 */

type Reading = number | null | undefined

export const memoryText = (mib: Reading) => (mib == null ? '—' : `${mib} MiB`)
export const cpuText = (percent: Reading) => (percent == null ? '—' : `${percent.toFixed(1)}%`)
