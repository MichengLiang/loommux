import { createContext, useContext } from 'react'
import type { DetailMeta } from './contribution'

export const PageContext = createContext<DetailMeta | null>(null)

export function usePage(): DetailMeta {
  const meta = useContext(PageContext)
  if (!meta) throw new Error('usePage 必须在 PageContext.Provider 内使用')
  return meta
}

/** 当前路由里 `$参数` 段的值，例如 `runs/$id` 上的 `{ id: 'run-8f2a' }`；没有参数的页是空对象。 */
export const ParamsContext = createContext<Readonly<Record<string, string>>>({})

export function useParams(): Readonly<Record<string, string>> {
  return useContext(ParamsContext)
}
