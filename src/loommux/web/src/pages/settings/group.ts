import type { ComponentType } from 'react'

import type { LucideIcon } from 'lucide-react'

/**
 * 应用自己的一组设置（showhouse 的 02 号书 :ref:`应用自己的设置`）：`src/setting-groups/<编号>/` 下的 meta.ts 导出它，
 * 旁边的 rows.tsx 默认导出画出各行的组件。编号取目录名，大纲与 `?section=` 的链接用它。
 */
export type SettingGroupMeta = {
  /** 组名，一个词。 */
  title: string
  /** 大纲里的图标。 */
  icon: LucideIcon
  /** 各组的先后，用 10/20/30 留间隔。它们都排在旋钮的几组后面。 */
  order: number
}

export type SettingGroup = SettingGroupMeta & { id: string; Component: ComponentType }

const metas = import.meta.glob<{ meta: SettingGroupMeta }>('/src/setting-groups/*/meta.ts', {
  eager: true,
})
const rows = import.meta.glob<{ default: ComponentType }>('/src/setting-groups/*/rows.tsx', {
  eager: true,
})

function collect(): readonly SettingGroup[] {
  const groups = Object.entries(metas).map(([path, { meta }]): SettingGroup => {
    const Component = rows[path.replace('meta.ts', 'rows.tsx')]?.default
    if (!Component) throw new Error(`缺 rows.tsx：${path}`)
    return { ...meta, id: path.split('/').at(-2)!, Component }
  })
  if (new Set(groups.map((group) => group.order)).size < groups.length)
    throw new Error('src/setting-groups/ 里有两组的 order 相同')
  return groups.sort((a, b) => a.order - b.order)
}

/** 应用没有这个目录时是空的，设置页上只有旋钮。 */
export const SETTING_GROUPS = collect()
