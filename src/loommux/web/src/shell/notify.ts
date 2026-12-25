import type { ReactNode } from 'react'

import { createToastManager } from '@/components/ui/toast'

export type Notice = {
  /** 一类事一个编号：这一条还在时再说，就地换成新的，不叠第二条。 */
  id: string
  icon: ReactNode
  text: string
  /** 去看它的地址。 */
  link: { label: string; href: string }
  /** 留着，等人去看或关掉；不写时五秒以后自己收起。 */
  stays?: boolean
  /** 这一条没有了：点走、关掉，或自己收起。 */
  onGone?: () => void
}

/** Notices 画的那一份，应用不直接用它。 */
export const manager = createToastManager<Pick<Notice, 'icon' | 'link'>>()

/** 自己收起的，看得见它多久。 */
const SHOWN_MS = 5_000

/**
 * 窗口不在眼前时说的那几条，等它回来才开始计时。说了以后窗口才离开的，Base UI 自己停表；它有提示时才开始听窗口，先离开、
 * 后说的听不到。
 */
const unseen = new Set<string>()

function startTimers() {
  for (const id of unseen) manager.update(id, { timeout: SHOWN_MS })
  unseen.clear()
}

/**
 * 说一声（showhouse 的 02 号书 :ref:`提示条`）：人没有看着的一件事有了结果。人刚做完一件事，结果写在做的地方，不用它。
 * 组合根把 Notices 交给 AppShell 的 notices，说的才画得出来。
 */
export function notify({ id, icon, text, link, stays = false, onGone }: Notice) {
  const waits = !stays && !document.hasFocus()
  if (waits) {
    unseen.add(id)
    window.addEventListener('focus', startTimers, { once: true })
  } else unseen.delete(id)
  manager.add({
    id,
    title: text,
    data: { icon, link },
    timeout: stays || waits ? 0 : SHOWN_MS,
    onClose: onGone,
  })
}

/** 收走这一条；没有它时什么也不做。 */
export const dismiss = (id: string) => manager.close(id)
