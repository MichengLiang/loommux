import { Boxes } from 'lucide-react'
import type { PageMeta } from '@/shell/contribution'

export const meta = {
  order: 10,
  title: '对象',
  icon: Boxes,
  header: 'sticky',
  // 正文全给面板：一列的宽度是阅读的行宽，放得下几列就排几列，不受默认阅读列的上限。
  maxWidth: '100%',
} satisfies PageMeta
