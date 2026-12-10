import type { ComponentProps } from 'react'
import { cn } from 'cn'

// 木棉花：五片厚实的肉质花瓣，花心是一簇深色雄蕊。花心用半透明墨叠在花瓣上取得同色相的深红。
// 花的红写在花自己身上，不是皮肤的令牌：页面的配色是 shadcn 默认，红色只说“撤不回来”与这朵花。
// 深色下提亮一档，在灰底上仍是同一朵花。
const petal = 'M12 12C8.9 10.2 8.6 5.1 12 2.2C15.4 5.1 15.1 10.2 12 12Z'

/** 木棉的品牌标记：那朵五瓣花。其余 svg 属性原样透传。 */
export function MumianMark({ className, ...props }: ComponentProps<'svg'>) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      className={cn('text-[oklch(0.62_0.2_36)] dark:text-[oklch(0.72_0.17_40)]', className)}
      {...props}
    >
      {[0, 72, 144, 216, 288].map((angle) => (
        <path key={angle} d={petal} transform={`rotate(${angle} 12 12)`} />
      ))}
      <circle cx="12" cy="12" r="1.9" />
      <circle cx="12" cy="12" r="1.9" fill="black" fillOpacity={0.4} />
    </svg>
  )
}
