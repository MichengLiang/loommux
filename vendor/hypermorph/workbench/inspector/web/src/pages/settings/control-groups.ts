import { BookOpenText, Palette, SlidersHorizontal, Sparkles, type LucideIcon } from 'lucide-react'

import type { SettingControl } from '@/settings/control'
import { CONTROLS } from '@/settings/schema'

/**
 * 旋钮的几组在大纲里的编号与图标。旋钮只写自己归哪一组（settings/ 不认识图标）；应用加的旋钮用了别的组名时，
 * 编号就是组名，图标是通用的那一个。
 */
const KNOWN: Record<string, { id: string; icon: LucideIcon }> = {
  外观: { id: 'appearance', icon: Palette },
  阅读: { id: 'reading', icon: BookOpenText },
  动效: { id: 'motion', icon: Sparkles },
}

type ControlGroup = { id: string; title: string; icon: LucideIcon; controls: SettingControl[] }

function collect(): readonly ControlGroup[] {
  const groups = new Map<string, ControlGroup>()
  for (const control of CONTROLS) {
    const title = control.section
    const group = groups.get(title)
    if (group) group.controls.push(control)
    else
      groups.set(title, {
        ...(KNOWN[title] ?? { id: title, icon: SlidersHorizontal }),
        title,
        controls: [control],
      })
  }
  return [...groups.values()]
}

/** 按旋钮的 order 排：组的先后取组里第一个旋钮的位置。 */
export const CONTROL_GROUPS = collect()
