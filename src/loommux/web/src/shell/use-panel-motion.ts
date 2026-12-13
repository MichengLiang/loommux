import { animate, useMotionValue, useMotionValueEvent } from 'motion/react'
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from 'react'
import { flushSync } from 'react-dom'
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
    halt(running)
    // 中途交给指针时保留当前宽度，松手再恢复最小尺寸，避免接手的一帧突然吸附。
  }, [])

  const restoreConstraints = useCallback(() => setMinSize(WIDTH_MIN), [])

  const animateTo = useCallback(
    (requested: number) => {
      const panel = panelRef.current
      if (!panel) return
      const run = () => {
        const to = Math.min(requested, maxPanelWidth())
        halt(running)
        const reduced =
          parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--dur-move')) ===
          0
        if (reduced || Math.abs(width.get() - to) < 0.1) {
          panel.resize(to)
          width.jump(to)
          setMinSize(WIDTH_MIN)
          return
        }
        // 库会把 48–176px 之间的尺寸吸到端点；只在动画开始与落定时修改约束。
        setMinSize(WIDTH_ICON)
        const animation = animate(width, to, {
          type: 'spring',
          // 接近临界阻尼，改向时继承速度，但不以明显回弹越过分栏边界。
          stiffness: 800,
          damping: 58,
          restDelta: 0.1,
          restSpeed: 2,
          onUpdate: (px) => {
            if (running.current !== animation) return
            if (!panelRef.current) {
              halt(running)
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
            halt(running)
            width.jump(constrained)
            // 目标仍在边界之内（例如收起）时，从边界继续走向目标，不能把这次请求丢在半路。
            if (requested < limit) {
              run()
              return
            }
            setMinSize(WIDTH_MIN)
          },
          onComplete: () => {
            if (running.current !== animation) return
            running.current = null
            /*
              约束一变，库就重新登记这一组分栏，登记时丢掉正在进行的拖拽。留给 React 稍后渲染时，在落定与渲染
              之间按住接缝，拖拽随即没了；所以当场改完。
            */
            flushSync(() => setMinSize(WIDTH_MIN))
          },
        })
        running.current = animation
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

/**
 * 停下正在进行的开合，它落定时的收尾不再做。Motion 的 stop() 先把动画推进到此刻，推进以后正好到头时照样调
 * onComplete，有时晚到下一段已经开始以后。所以每一段只在 running 还是自己时才动手：晚到的那一声若当成新的一段
 * 落定，侧栏还是图标宽，用户刚点的展开就被改回收起。
 */
function halt(running: RefObject<ReturnType<typeof animate> | null>) {
  const animation = running.current
  running.current = null
  animation?.stop()
}

/** 分栏组里两栏一共多宽，接缝不算；库的百分比是对它说的。 */
export function splitWidth() {
  const group = document.querySelector('[data-slot="resizable-panel-group"]')!
  const handle = document.querySelector('[data-slot="resizable-handle"]')!
  return group.getBoundingClientRect().width - handle.getBoundingClientRect().width
}

const maxPanelWidth = () => Math.min(WIDTH_MAX, splitWidth() - CONTENT_MIN)
