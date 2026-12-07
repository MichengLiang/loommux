import { createContext, useContext } from 'react'

import type { Settings } from './schema'
import { prefersDark } from './store'

export type SettingsApi = {
  settings: Settings
  set: <K extends keyof Settings>(key: K, value: Settings[K]) => void
  reset: () => void
}

/**
 * Context 对象与 hook 住在这里，Provider 住在 provider.tsx。
 * 分开是因为 Fast Refresh：一个模块要么只导出组件，要么只导出函数，
 * 混在一起会让热更新退化成整页刷新。
 */
export const SettingsContext = createContext<SettingsApi | null>(null)

export function useSettings(): SettingsApi {
  const api = useContext(SettingsContext)
  if (!api) throw new Error('useSettings 必须在 SettingsProvider 内使用')
  return api
}

export { prefersDark }
