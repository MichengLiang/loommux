import { ArrowDown } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useRef, type ReactNode } from 'react'
import { useStickToBottom } from 'use-stick-to-bottom'

import { cn } from 'cn'

import { Button } from '@/components/ui/button'

/** 停在底部时跟着走，由 use-stick-to-bottom 判断；它没有管到的两处补在这里。 */
function useFollowing() {
  // 贴回底部不做动画：跟随是在赶上内容，不是在解释一次位移。
  const { scrollRef, contentRef, isAtBottom, scrollToBottom, state } = useStickToBottom({
    initial: 'instant',
    resize: 'instant',
  })
  const pin = useCallback(() => {
    // 经 state 滚，库才认得出这不是人滚的。
    // oxlint-disable-next-line react/immutability -- 这是库交出来给外面写的那一份，不是渲染用的值。
    state.scrollTop = scrollRef.current!.scrollHeight
  }, [scrollRef, state])
  // 库等内容量过一次高才去底部，那时最前面几行已经画出来一帧。
  useLayoutEffect(pin, [pin])
  // 库只看内容变高变矮。框自己变了（窗口拉矮、底下多出一栏原因）也要贴回底部，不然遮住的正是最后几行。框变高时浏览器把
  // 滚动收回来一截，库当成人往上翻、不再跟着走，而且晚一点才这样判；所以下一帧再说一次停在底部。
  useEffect(() => {
    const watch = new ResizeObserver(() => {
      const { scrollHeight, clientHeight, scrollTop } = scrollRef.current!
      if (!state.isAtBottom && scrollHeight - clientHeight - scrollTop > 1) return
      pin()
      requestAnimationFrame(() => void scrollToBottom('instant'))
    })
    watch.observe(scrollRef.current!)
    return () => watch.disconnect()
  }, [pin, scrollRef, scrollToBottom, state])
  return { scrollRef, contentRef, isAtBottom, scrollToBottom }
}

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
  const { scrollRef, contentRef, isAtBottom, scrollToBottom } = useFollowing()
  /** 往前画的那一下，正在读的那一行离底有多远；画好以后照它放回原处。 */
  const held = useRef<number | null>(null)
  useLayoutEffect(() => {
    const node = scrollRef.current
    if (!node || held.current === null) return
    node.scrollTop = node.scrollHeight - held.current
    held.current = null
    // 前面都画完了，按钮就不在了，焦点交给它管的那一块。
    if (!node.contains(document.activeElement)) node.focus({ preventScroll: true })
  })

  return (
    <div className={cn('relative flex min-h-0 flex-col', className)}>
      <section
        ref={scrollRef}
        data-slot="log"
        aria-label={label}
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 里面多半没有可聚焦的东西，不聚焦这一块，只用键盘的人滚不动它。
        tabIndex={0}
        className="min-h-0 overflow-y-auto"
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
