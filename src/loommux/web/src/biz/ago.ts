/*
 * 最后操作离现在多久。最后操作是 Python 写的带时区的墙上时间（ISO 8601），这里只做“现在减去它”的算术；
 * 什么算操作、什么算在跑，都在 Python 那一侧判（docs/explanation/recycling.rst 的“最后操作与回收”）。
 */
import { useEffect, useState } from 'react'

const MINUTE = 60_000

/** 每 every 毫秒换一次的此刻：“几分钟前”自己往前走，不靠看板的刷新（没有新读数时看板不出新版本）。 */
export function useNow(every = 10_000): number {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), every)
    return () => clearInterval(timer)
  }, [every])
  return now
}

const minutesSince = (iso: string, now: number): number => (now - Date.parse(iso)) / MINUTE

/** 过了多久：“12 分钟”“2 小时 27 分钟”“3 天”；不到一分钟是 null。 */
export function lasting(iso: string, now: number): string | null {
  const minutes = Math.floor(minutesSince(iso, now))
  if (minutes < 1) return null
  if (minutes < 60) return `${minutes} 分钟`
  const hours = Math.floor(minutes / 60)
  if (hours >= 24) return `${Math.floor(hours / 24)} 天`
  return minutes % 60 === 0 ? `${hours} 小时` : `${hours} 小时 ${minutes % 60} 分钟`
}

export function ago(iso: string, now: number): string {
  const time = lasting(iso, now)
  return time === null ? '刚刚' : `${time}前`
}

/** 完整的时刻，悬停时给。 */
export const moment = (iso: string): string =>
  new Date(iso).toLocaleString('zh-CN', { hour12: false })
