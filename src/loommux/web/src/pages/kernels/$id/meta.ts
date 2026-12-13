import type { DetailMeta } from '@/shell/contribution'

export const meta = {
  title: ({ id }) => id,
  header: 'sticky-actions',
  maxWidth: '100%',
} satisfies DetailMeta
