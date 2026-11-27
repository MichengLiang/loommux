import { Cpu } from 'lucide-react'
import type { PageMeta } from '@/shell/contribution'

export const meta = {
  order: 10,
  zh: 'kernel 们',
  en: 'Kernels',
  blurb: '每个 kernel 的此刻：最近一格、原文、监视与环境的话',
  icon: Cpu,
  header: 'sticky',
} satisfies PageMeta
