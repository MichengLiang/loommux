import { ArrowDown } from 'lucide-react'
import { useLayoutEffect, useRef, type ReactNode } from 'react'
import { useStickToBottom } from 'use-stick-to-bottom'

import { cn } from 'cn'

import { Button } from '@/components/ui/button'

/**
 * 不断增长的输出在里面滚的那一块（showhouse 的 02 号书《不断增长的输出》）：停在底部时跟着新内容走，往上翻了就停住；
 * 离开底部时，右下角浮出“回到底部”。画成什么样由调用方定，这里只管滚。
 *
 * 高度由 className 给：在分栏里占满那一栏，单独放时写一个最大高度。
 */
export function LogView({
  label,
  earlier,
  className,
  children,
}: {
  /** 这一块的名字，读屏软件念它。 */
  label: string
  /** 前面还有多少行没有画，与怎样往前画一段；都画了就不给。 */
  earlier?: { count: number; onShow: () => void }
  className?: string
  children: ReactNode
}) {
  // 贴回底部不做动画：跟随是在赶上内容，不是在解释一次位移。
  const { scrollRef, contentRef, isAtBottom, scrollToBottom } = useStickToBottom({
    initial: 'instant',
    resize: 'instant',
  })
  /** 往前画的那一下，正在读的那一行离底有多远；画好以后照它放回原处。 */
  const held = useRef<number | null>(null)
  useLayoutEffect(() => {
    const node = scrollRef.current
    if (!node || held.current === null) return
    node.scrollTop = node.scrollHeight - held.current
    held.current = null
  })

  return (
    <div className={cn('relative flex min-h-0 flex-col', className)}>
      <section
        ref={scrollRef}
        data-slot="log"
        aria-label={label}
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 里面多半没有可聚焦的东西，不聚焦这一块，只用键盘的人滚不动它。
        tabIndex={0}
        className="min-h-0 overflow-y-auto focus-visible:outline-offset-[-2px]"
      >
        <div ref={contentRef} className="px-3 py-2">
          {earlier && earlier.count > 0 && (
            <Button
              variant="ghost"
              size="sm"
              className="mb-1 -ml-2"
              onClick={() => {
                const node = scrollRef.current!
                held.current = node.scrollHeight - node.scrollTop
                earlier.onShow()
              }}
            >
              {`前面还有 ${earlier.count.toLocaleString('zh-CN')} 行`}
            </Button>
          )}
          {children}
        </div>
      </section>
      {!isAtBottom && (
        // 盖在内容上，不占行：出现与消失都不挪动正文。
        <Button
          variant="outline"
          size="sm"
          className="bg-card absolute right-4 bottom-3 shadow-sm"
          onClick={() => {
            void scrollToBottom('instant')
            // 按钮这就不在了，焦点交给它管的那一块。
            scrollRef.current?.focus()
          }}
        >
          <ArrowDown data-icon="inline-start" />
          回到底部
        </Button>
      )}
    </div>
  )
}
