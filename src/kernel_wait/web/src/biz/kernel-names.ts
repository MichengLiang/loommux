/*
 * 此刻有哪些 kernel：用它的页面各自持有目录。切页时旧页释放、新页在同一次提交里再持有，声明没变，服务端不再送一份；
 * @hypermorph/state 留着的那一份跟着服务端的组，新页接着读它（Hypermorph 的“目录在同一份观察里”）。
 */
import { useMemo } from 'react'

import { useDirectory } from '@/components/live/watching'

import { kernelNames } from './kernel'

/** null：目录还没到；空数组：确实没有 kernel。 */
export function useKernelNames(): readonly string[] | null {
  const directory = useDirectory()
  return useMemo(() => (directory === null ? null : kernelNames(directory)), [directory])
}
