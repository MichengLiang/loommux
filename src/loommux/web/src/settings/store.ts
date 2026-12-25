import { type SettingControl, type SettingsRoot, fits } from './control'
import { CONTROLS, DEFAULTS, type Settings } from './schema'
import { STORAGE_KEY } from './storage-key'

/*
 * 设置以存储里的为准（showhouse 的 02 号书 :ref:`设置以存储里的为准`）：同一个应用开着的几个标签页读写同一份，页面手上不另留一份。
 */

/** 写不进存储时，这一页改过的那一份；写得进就是 null。 */
let unsaved: string | null = null

function read(): string | null {
  if (unsaved !== null) return unsaved
  try {
    return localStorage.getItem(STORAGE_KEY)
  } catch {
    // 浏览器不许这个网站存东西时，一碰 localStorage 就抛。
    return null
  }
}

function parse(raw: string | null): Settings {
  if (!raw) return DEFAULTS
  try {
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

let seen: { raw: string | null; settings: Settings } = { raw: null, settings: DEFAULTS }

/** 此刻的设置。存储没变就交回同一个对象：useSyncExternalStore 按身份比，每次都是新的会一直重画。 */
export function load(): Settings {
  const raw = read()
  if (raw !== seen.raw) seen = { raw, settings: parse(raw) }
  return seen.settings
}

const readers = new Set<() => void>()
const announce = () => readers.forEach((reader) => reader())

/** 浏览器只把 storage 事件给别的标签页，自己改的由 change 说；整个存储清空时 key 是 null。 */
function onStorage({ key }: StorageEvent) {
  if (key === STORAGE_KEY || key === null) announce()
}

/** 设置变了叫一声，这一页改的、别的标签页改的都算；交回的函数取消它。 */
export function subscribe(reader: () => void) {
  if (readers.size === 0) window.addEventListener('storage', onStorage)
  readers.add(reader)
  return () => {
    readers.delete(reader)
    if (readers.size === 0) window.removeEventListener('storage', onStorage)
  }
}

/** 只换这几项，其余从存储现读：别的标签页刚改的留得下。 */
export function change(some: Partial<Settings>) {
  const raw = JSON.stringify({ ...load(), ...some })
  try {
    localStorage.setItem(STORAGE_KEY, raw)
    unsaved = null
  } catch {
    unsaved = raw
  }
  announce()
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
