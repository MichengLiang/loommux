import { createContext, useContext } from 'react'

import type { CurrentPage, RouteParams } from './contribution'

export const PageContext = createContext<CurrentPage | null>(null)

export function usePage(): CurrentPage {
  const page = useContext(PageContext)
  if (!page) throw new Error('usePage 必须在 PageContext.Provider 内使用')
  return page
}

/** 当前路由的参数；没有参数的页是空对象。 */
export const ParamsContext = createContext<RouteParams>({})

export function useParams(): RouteParams {
  return useContext(ParamsContext)
}
