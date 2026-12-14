import { type SettingControl, type SettingsRoot, fits } from './control'
import { CONTROLS, DEFAULTS, type Settings } from './schema'
import { STORAGE_KEY } from './storage-key'

export function load(): Settings {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return DEFAULTS
    const saved = JSON.parse(raw) as Partial<Settings> | null
    // 只投影当前旋钮：新项取默认值，已移除的键不再回写；形状不配这一种旋钮的（旧版本留下的、手改坏的）也取默认值。
    return Object.fromEntries(
      CONTROLS.map((control) => {
        const value = saved?.[control.key]
        return [control.key, fits(control, value) ? value : control.fallback]
      }),
    )
  } catch {
    return DEFAULTS
  }
}

export function persist(settings: Settings) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(settings))
  } catch {
    // 隐私模式下 localStorage 会抛；设置活在这一屏里也够用。
  }
}

const systemDark = () => window.matchMedia('(prefers-color-scheme: dark)')

export const prefersDark = () => systemDark().matches

/** 系统在深浅之间切换时叫一声；交回的函数取消它。 */
export function watchSystem(onChange: () => void) {
  const query = systemDark()
  query.addEventListener('change', onChange)
  return () => query.removeEventListener('change', onChange)
}

// load 已经按种类核对过值的形状，这里照种类把它交给对应的 apply。
function applyOne(control: SettingControl, root: SettingsRoot, value: Settings[string]) {
  if (control.kind === 'list') control.apply(root, value as readonly string[])
  // null 只有声明了 none 的范围型旋钮读得回来（fits）。
  else if (control.kind === 'range' && control.none !== undefined)
    control.apply(root, value as number | null)
  else if (control.kind === 'range') control.apply(root, value as number)
  else control.apply(root, value as string | number)
}

/**
 * 每个旋钮拥有自己的 DOM 应用函数，避免增加旋钮时再维护一份中央 apply 清单。
 */
export function apply(settings: Settings) {
  const root = document.documentElement

  for (const control of CONTROLS) applyOne(control, root, settings[control.key])
}
