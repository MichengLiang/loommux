/**
 * 侧栏几何的两个事实：宽度、是否收起。
 *
 * 为什么不并进设置页那套 store：那边五个旋钮改的是「正文怎么读」，这里改的
 * 是「工作区怎么分」。所服务不同，坑就不同——合成一处，「恢复默认」会连
 * 家具一起搬走，而用户没盯着那一下。
 */

import { SHELL_KEY } from '@/settings/storage-key'

/** 三个边界都不是拍的：176 是中文导航不被挤压的下限；360 是导航不再需要更宽的上限。 */
export const WIDTH_MIN = 176
export const WIDTH_MAX = 360
/** 收起态的像素宽度，由 AppShell 同时交给 Panel 与 --sidebar-width-icon。 */
export const WIDTH_ICON = 48
export const WIDTH_DEFAULT = 256

/**
 * 正文至少还要装得下的宽度：33 字 × 14px = 462px，加左右 64px 内边距。
 *
 * 它是**正文那一栏的 minSize**，不是侧栏的 maxSize。差别在约束的写法上：
 * 侧栏的上限如果用一个随视口变化的数去算，每次窗口缩小都要改一次 prop，
 * 而库在改 prop 时会重新分配布局（实测 1440→800，侧栏从 360 掉到 199）。
 * 把「正文不能窄于 526」写死，侧栏的上限就由求解器推出来，约束只有一组。
 */
export const CONTENT_MIN = 462 + 64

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
