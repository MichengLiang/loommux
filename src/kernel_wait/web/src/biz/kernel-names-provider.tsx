/* 在组合根持有一次目录，把其中的 kernel 名单交给各页（理由见 kernel-names.ts）。 */
import type { ReactNode } from 'react'

import { useDirectory } from '@/components/live/watching'

import { kernelNames } from './kernel'
import { KernelNames } from './kernel-names'

export function KernelNamesProvider({ children }: { children: ReactNode }) {
  const directory = useDirectory()
  return (
    <KernelNames.Provider value={directory === null ? null : kernelNames(directory)}>
      {children}
    </KernelNames.Provider>
  )
}
