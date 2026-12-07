import { createContext, useContext } from 'react'
import type { PageMeta } from './contribution'

export const PageContext = createContext<PageMeta | null>(null)

export function usePage(): PageMeta {
  const meta = useContext(PageContext)
  if (!meta) throw new Error('usePage 必须在 PageContext.Provider 内使用')
  return meta
}
