/*
 * 一格跑了多久的写法。门那一页的第一行（“Out[4] · 7 ms”）由 Python 的 loommux/observer/page.py 说，页面这一个是同一条
 * 规则的第二份：不到一秒写整数毫秒，一秒以上写一位小数的秒，不换算成分钟，好与闹钟的秒数直接比。
 *
 * 为什么没有让 Python 说：门那一页是等待的一方在 Python 里拼出来的，只有一次等待里才有它；页面要一直显示，不能为一句话
 * 去开一次等待。两份说法因此要一起改：这一条与 observer/page.py 的 format_duration 改一处就改两处。
 */

const MILLISECONDS = 1000

/** 两个时刻相差几秒。Date 只到毫秒，各舍一次再相减，会与 Python 算的差 1 ms：毫秒后面的三位自己接上。 */
function secondsBetween(from: string, to: string): number {
  const micros = (iso: string) =>
    Date.parse(iso) * 1000 + Number(/\.\d{3}(\d{3})/.exec(iso)?.[1] ?? 0)
  return (micros(to) - micros(from)) / 1_000_000
}

/**
 * 从 from 到 to 干活干了几秒：两个时刻之差减去中间电脑睡着的 asleep 秒。睡着的怎样认出来在 Python 那一侧
 * （docs/explanation/keeper.rst 的“时刻用墙上的钟，时长不算睡着的那一段”），这是 contract/clocks.py 的 worked 的第二份。
 */
export const secondsWorked = (from: string, to: string, asleep: number): number =>
  Math.max(secondsBetween(from, to) - asleep, 0)

/** 秒数说成人读的一格：`7 ms`、`1.4 s`。负的按 0 算（时钟回拨时结束时刻会早于开始时刻）。 */
export function formatDuration(seconds: number): string {
  const milliseconds = Math.round(Math.max(seconds, 0) * MILLISECONDS)
  return milliseconds < MILLISECONDS ? `${milliseconds} ms` : `${seconds.toFixed(1)} s`
}
