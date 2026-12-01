/*
 * 在场说成一句话（docs/explanation/recycling.rst 的“在场：有人一直踩，就别收”）：有人按住时写几处，没人按住时写最后一次见到
 * 人是多久以前（“在场：3 分钟前”，与“最后操作”一栏同样的说法与宽度）。数是看板行上这一家的数（看板按一家投影在场簿），
 * 页面不另判；看板的在场一栏与 kernel 卡片说的是同一句。
 */
import { ago } from './ago'

export interface Presence {
  /** 这一家此刻开着的按住连接数。 */
  attendees: number
  /** 这一家最近一次见到人的时刻；null 是这一家没人声明过在场。 */
  last_seen: string | null
}

/** 没声明过的交回 null：没有信号，就什么都不说。 */
export function presenceText(presence: Presence, now: number): string | null {
  if (presence.attendees > 0) return `按住 ${presence.attendees} 处`
  return presence.last_seen === null ? null : ago(presence.last_seen, now)
}
