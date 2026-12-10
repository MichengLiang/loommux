import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'

import { SettingsContext, type SettingsApi } from './context'
import { DEFAULTS, type Settings } from './schema'
import { apply, load, persist } from './store'

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<Settings>(load)

  useEffect(() => {
    apply(settings)
    persist(settings)
  }, [settings])

  // 「跟随系统」要真的跟随：系统在日落时换色，这一页不能等到刷新才变。
  useEffect(() => {
    if (settings.theme !== 'system') return
    const mq = window.matchMedia('(prefers-color-scheme: dark)')
    const sync = () => apply(settings)
    mq.addEventListener('change', sync)
    return () => mq.removeEventListener('change', sync)
  }, [settings])

  const set = useCallback<SettingsApi['set']>((key, value) => {
    setSettings((current) => ({ ...current, [key]: value }))
  }, [])

  const reset = useCallback(() => setSettings(DEFAULTS), [])

  const api = useMemo(() => ({ settings, set, reset }), [settings, set, reset])

  return <SettingsContext value={api}>{children}</SettingsContext>
}
