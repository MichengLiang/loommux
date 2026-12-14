/*
 * 输出里的一行（use-rows.ts）：一行字照程序自己的颜色；一张图按原尺寸，最宽到容器为止，看哪一块、多大，是写代码的人在 kernel 里
 * 定好再 display 的。
 */
import { memo } from 'react'

import { Runs } from '@/components/live/ansi'

import { isPicture, type Row } from './use-rows'

export const RowView = memo(function RowView({ row }: { row: Row }) {
  if (isPicture(row))
    return (
      // 上下的空用内边距：外边距伸到这一行外面，量行高时量不到。
      <div className="py-2">
        <img
          src={`data:${row.mime};base64,${row.data}`}
          alt={row.alt}
          className="block h-auto max-w-full"
        />
      </div>
    )
  return row.length === 0 ? '\n' : <Runs line={row} />
})
