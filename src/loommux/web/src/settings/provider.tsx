import { useEffect, useMemo, useSyncExternalStore, type ReactNode } from 'react'

import { SettingsContext, type SettingsApi } from './context'
import { apply, change, load, reset, subscribe, watchSystem } from './store'

const set: SettingsApi['set'] = (key, value) => change({ [key]: value })

export function SettingsProvider({ children }: { children: ReactNode }) {
  const settings = useSyncExternalStore(subscribe, load)

  useEffect(() => apply(settings), [settings])

  // 「跟随系统」要真的跟随：系统在日落时换色，这一页不能等到刷新才变。
  useEffect(() => {
    if (settings.theme !== 'system') return
    return watchSystem(() => apply(settings))
  }, [settings])

  const api = useMemo(() => ({ settings, set, reset }), [settings])

  return <SettingsContext value={api}>{children}</SettingsContext>
}
