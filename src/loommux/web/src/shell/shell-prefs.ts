/**
 * 侧栏几何的两个事实：宽度、是否收起。
 * 它们存在自己的键里、不进设置，理由见 showhouse 的 02 号书 :ref:`设置与侧栏几何分开存`。
 */

import { control as fontSize } from '@/settings/controls/fontSize'
import { control as measure } from '@/settings/controls/measure'
import { SHELL_KEY } from '@/settings/storage-key'

/** 两个边界由内容推出：176 是中文导航不被挤压的下限；360 是导航不再需要更宽的上限。 */
export const WIDTH_MIN = 176
export const WIDTH_MAX = 360
/** 收起态的像素宽度，由 AppShell 同时交给 Panel 与 --sidebar-width-icon。 */
export const WIDTH_ICON = 48
export const WIDTH_DEFAULT = 256

/**
 * 正文至少还要装得下的宽度：默认字号下、默认行宽的一行字，加左右 64px 内边距。
 * 两个默认取自字号与行宽两个旋钮的 fallback，默认值改了，这里跟着变。
 *
 * 它是**正文那一栏的 minSize**，不是侧栏的 maxSize。差别在约束的写法上：
 * 侧栏的上限如果用一个随视口变化的数去算，每次窗口缩小都要改一次 prop，
 * 而库在改 prop 时会重新分配布局（实测 1440→800，侧栏从 360 掉到 199）。
 * 把「正文不能窄于这个数」写死，侧栏的上限就由求解器推出来，约束只有一组。
 */
export const CONTENT_MIN = measure.fallback * fontSize.fallback + 64

export type ShellPrefs = { width: number; collapsed: boolean }

const FALLBACK: ShellPrefs = { width: WIDTH_DEFAULT, collapsed: false }

export function loadShellPrefs(): ShellPrefs {
  try {
    const raw = localStorage.getItem(SHELL_KEY)
    if (!raw) return FALLBACK
    const saved = JSON.parse(raw) as Partial<ShellPrefs>
    const width = Number(saved.width)
    return {
      width: Number.isFinite(width)
        ? Math.min(WIDTH_MAX, Math.max(WIDTH_MIN, Math.round(width)))
        : FALLBACK.width,
      collapsed: saved.collapsed === true,
    }
  } catch {
    return FALLBACK
  }
}

export function saveShellPrefs(prefs: ShellPrefs) {
  try {
    localStorage.setItem(SHELL_KEY, JSON.stringify(prefs))
  } catch {
    // 隐私模式下会抛；活在这一屏里也够用，与 settings/store 同一取舍。
  }
}
