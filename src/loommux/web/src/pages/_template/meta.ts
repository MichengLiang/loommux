import { Layers } from 'lucide-react'
import type { PageMeta } from '@/shell/contribution'

export const meta = {
  order: 60,
  zh: '页面标题',
  en: 'YourPage',
  blurb: '这一页回答什么',
  icon: Layers,
  header: 'sticky',
} satisfies PageMeta
