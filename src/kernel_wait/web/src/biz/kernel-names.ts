/*
 * 此刻有哪些 kernel：整页持有一次目录（KernelNamesProvider），各页从这里读。两页都要它，持有放在组合根：切页时目录
 * 不随旧页释放、新页再持有而落回“还没收到”（@hypermorph/state 在最后一位持有者释放时丢掉手里的目录，紧接着再持有时
 * 声明没变，服务端不会再送一份：Hypermorph#136）。那份缺陷修好以后，各页自己持有目录就行。
 */
import { createContext, useContext } from 'react'

/** null：目录还没到；空数组：确实没有 kernel。 */
export const KernelNames = createContext<readonly string[] | null>(null)

export function useKernelNames(): readonly string[] | null {
  return useContext(KernelNames)
}
