/*
 * 用它的会话还在不在，说成一句话（docs/explanation/pages.rst 的“界面上的名字”）。数是看板行上这一家的数（看板按一家投影
 * 在场簿），页面不另判。
 */
import { lasting } from './ago'
import type { Row } from './objects.generated'

/** 看板行上的两样：attendees 是这一家此刻开着的按住连接数；last_seen 是最近一次见到人的时刻，null 是这一家没人声明过在场。 */
export type Presence = Pick<Row, 'attendees' | 'last_seen'>

/** 已经写着“会话”的地方（表头下面）用的短说法。 */
export function session({ attendees, last_seen }: Presence, now: number): string {
  if (attendees > 0) return '连接中'
  if (last_seen === null) return '没有'
  const time = lasting(last_seen, now)
  // 不说刚断开：没有一直连着、隔半分钟点一下的那一家，此刻也在。
  return time === null ? '刚刚还在' : `断开 ${time}`
}

export const sessionText = (presence: Presence, now: number): string =>
  presence.attendees === 0 && presence.last_seen === null
    ? '没有会话'
    : `会话${session(presence, now)}`
