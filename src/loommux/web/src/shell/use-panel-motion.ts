import { animate, useMotionValue, useMotionValueEvent } from 'motion/react'
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from 'react'
import type { PanelImperativeHandle } from 'react-resizable-panels'

import { CONTENT_MIN, WIDTH_ICON, WIDTH_MAX, WIDTH_MIN } from './shell-prefs'

/**
 * Panel 管真实分栏，MotionValue 保留位置与速度，也为侧栏内部的退场提供同一份进度。
 * Panel 的 onResize 晚于布局提交，动画帧直接同步 CSS，避免正文与侧栏错开一帧。
 */
export function usePanelMotion(
  panelRef: RefObject<PanelImperativeHandle | null>,
  initialWidth: number,
) {
  const width = useMotionValue(initialWidth)
  const [minSize, setMinSize] = useState(WIDTH_MIN)
  const running = useRef<ReturnType<typeof animate> | null>(null)

  useMotionValueEvent(width, 'change', (px) => {
    document.documentElement.style.setProperty('--shell-width', `${px}px`)
  })

  useEffect(() => () => running.current?.stop(), [])

  const stop = useCallback(() => {
    running.current?.stop()
    running.current = null
    // 中途交给指针时保留当前宽度，松手再恢复最小尺寸，避免接手的一帧突然吸附。
  }, [])

  const restoreConstraints = useCallback(() => setMinSize(WIDTH_MIN), [])

  const animateTo = useCallback(
    (requested: number) => {
      const panel = panelRef.current
      if (!panel) return
      const run = () => {
        const to = Math.min(requested, maxPanelWidth())
        running.current?.stop()
        const reduced =
          parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--dur-move')) ===
          0
        if (reduced || Math.abs(width.get() - to) < 0.1) {
          running.current = null
          panel.resize(to)
          width.jump(to)
          setMinSize(WIDTH_MIN)
          return
        }
        // 库会把 48–176px 之间的尺寸吸到端点；只在动画开始与落定时修改约束。
        setMinSize(WIDTH_ICON)
        running.current = animate(width, to, {
          type: 'spring',
          // 接近临界阻尼，改向时继承速度，但不以明显回弹越过分栏边界。
          stiffness: 800,
          damping: 58,
          restDelta: 0.1,
          restSpeed: 2,
          onUpdate: (px) => {
            if (!panelRef.current) {
              running.current?.stop()
              running.current = null
              setMinSize(WIDTH_MIN)
              return
            }
            const limit = maxPanelWidth()
            const constrained = Math.max(WIDTH_ICON, Math.min(px, limit))
            /*
              窗口可能在动画途中变窄。弹簧给出的宽度原样交给 Panel，由库按约束夹住：库的 resize()
              在请求等于它按新窗口推出的布局时直接返回，不记下请求布局，之后改 minSize 时库按变窄前
              的百分比重新登记，侧栏会缩到比边界更窄。视觉宽度另由 constrained 落在同一个边界上。
            */
            panel.resize(px)
            if (constrained === px) return
            running.current?.stop()
            running.current = null
            width.jump(constrained)
            // 目标仍在边界之内（例如收起）时，从边界继续走向目标，不能把这次请求丢在半路。
            if (requested < limit) {
              run()
              return
            }
            setMinSize(WIDTH_MIN)
          },
          onComplete: () => {
            running.current = null
            setMinSize(WIDTH_MIN)
          },
        })
      }
      run()
    },
    [panelRef, width],
  )

  return useMemo(
    () => ({ width, minSize, running, animateTo, stop, restoreConstraints }),
    [width, minSize, animateTo, stop, restoreConstraints],
  )
}

function maxPanelWidth() {
  const group = document.querySelector('[data-slot="resizable-panel-group"]')!
  const handle = document.querySelector('[data-slot="resizable-handle"]')!
  return Math.min(
    WIDTH_MAX,
    group.getBoundingClientRect().width - handle.getBoundingClientRect().width - CONTENT_MIN,
  )
}
