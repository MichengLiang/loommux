import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { usePanelRef, type PanelImperativeHandle } from 'react-resizable-panels'

import {
  WIDTH_DEFAULT,
  WIDTH_ICON,
  WIDTH_MIN,
  saveShellPrefs,
  type ShellPrefs,
} from './shell-prefs'
import { useDragFlag } from './use-drag-flag'
import { usePanelMotion } from './use-panel-motion'

/**
 * 壳的几何：宽度、收起态、拖拽与开合的接线。
 *
 * 从 AppShell 里分出来的唯一理由是**它是一条独立的变化轴**：改拖拽手感、
 * 改持久化、改边界判定，都只碰这个文件；改页面装配只碰 AppShell。
 * 两者混在一起时，AppShell 长到 140 行，而其中一半与"渲染什么"无关。
 */
export function useShellGeometry({
  isMobile,
  initial,
}: {
  isMobile: boolean
  initial: ShellPrefs
}) {
  /*
    宽度不进 React 状态。

    它是几何，不是渲染输入：拖拽时每帧都在变，而页面内容（六十行的表）
    不该跟着重渲染。所以这里只在首帧读一次，之后一律走 DOM 与 localStorage。
    open 表达用户的最新目标，立即更新；动画位置留在 MotionValue，不等待画面落定才接受下一次操作。
  */
  const [open, setOpen] = useState(() => !initial.collapsed)
  const saved = useRef<ShellPrefs>(initial)
  const panelRef = usePanelRef()

  const remember = useCallback((patch: Partial<ShellPrefs>) => {
    const next = { ...saved.current, ...patch }
    if (next.width === saved.current.width && next.collapsed === saved.current.collapsed) return
    saved.current = next
    saveShellPrefs(next)
  }, [])

  useRestoredShell({ isMobile, initial, panelRef })

  const beginDrag = useDragFlag()

  const motion = usePanelMotion(panelRef, initial.collapsed ? WIDTH_ICON : initial.width)

  // 拖拽从此刻的宽度接手：正在进行的开合动画先停下，不与指针抢同一个 Panel。
  const beginDragAndStop = useCallback(() => {
    motion.stop()
    beginDrag()
  }, [beginDrag, motion])

  const onResize = useCallback(
    (size: { inPixels: number }) => {
      /*
库按 APG 报的是「占整组的百分比」，读屏软件念出来是一个没有单位的数。
补一句像素值——它才是用户真正在调的那个量。
      */
      document
        .querySelector('[data-slot="resizable-handle"]')
        ?.setAttribute('aria-valuetext', `${Math.round(size.inPixels)} 像素`)

      // 动画期间的回报晚一帧；它不能覆盖 MotionValue 的当前位置或用户的最新目标。
      if (motion.running.current) return
      motion.width.jump(size.inPixels)
      const collapsed = size.inPixels <= WIDTH_ICON + 1
      // 收起的判定要给 shadcn：它靠这一位决定图标态。跨过边界时才动，不是每帧。
      setOpen((current) => (current === !collapsed ? current : !collapsed))
    },
    [motion.running, motion.width],
  )

  /*
    isUserInteraction 是库自己给的判断：pointer / keyboard 为真，命令式调用为假。
    用它区分「用户拖的」和「程序收的」——这两件事的几何归属不同，不能混着记。
    （没有这一层时，收起之后 onLayoutChanged 会拿着尚未更新的宽度把
    collapsed 覆盖回 false，刷新就回到展开。）
  */
  const endDrag = useCallback(
    (_layout: unknown, meta: { isUserInteraction?: boolean }) => {
      if (!meta?.isUserInteraction) return
      const size = panelRef.current?.getSize()
      if (!size) return
      const interrupted = motion.minSize === WIDTH_ICON
      const collapsed = size.inPixels < (WIDTH_ICON + WIDTH_MIN) / 2
      const px = collapsed ? WIDTH_ICON : Math.max(WIDTH_MIN, size.inPixels)
      if (interrupted) {
        motion.restoreConstraints()
        if (Math.abs(px - size.inPixels) > 0.5) panelRef.current?.resize(px)
      }
      // 收起时不记住 48px：那会把「上次的宽度」抹成图标条，再展开就回不去了。
      remember(collapsed ? { collapsed } : { width: Math.round(px), collapsed })
    },
    [panelRef, remember, motion],
  )

  /*
    目标在请求时落地；几何与文字由连续宽度驱动，不再由 open 一次切换整套布局。
    命令式变化不属于用户拖拽的 onLayoutChanged，持久化也在这个入口完成。
  */
  const handleOpenChange = useCallback(
    (next: boolean) => {
      remember({ collapsed: !next })
      setOpen(next)
      motion.animateTo(next ? saved.current.width : WIDTH_ICON)
    },
    [remember, motion],
  )

  /*
    双击复位。VS Code 与 Slack 的接缝都是这个约定：拖歪了，双击就回来。
    复位是命令式的，库只报 onLayoutChanged、不报 isUserInteraction，
    所以宽度得在这里自己记一次——不能指望后面有人替我们记。
  */
  const resetWidth = useCallback(() => {
    setOpen(true)
    motion.animateTo(WIDTH_DEFAULT)
    remember({ width: WIDTH_DEFAULT, collapsed: false })
  }, [motion, remember])

  return {
    open,
    width: motion.width,
    panelRef,
    minSize: motion.minSize,
    beginDrag: beginDragAndStop,
    stopMotion: motion.stop,
    endDrag,
    onResize,
    handleOpenChange,
    resetWidth,
  }
}

/** 首帧恢复上次的样子：宽度与收起态。只在挂载时发生一次。 */
function useRestoredShell({
  isMobile,
  initial,
  panelRef,
}: {
  isMobile: boolean
  initial: ShellPrefs
  panelRef: RefObject<PanelImperativeHandle | null>
}) {
  const restored = useRef(false)

  // 首帧就要拿到宽度：晚一帧，侧栏就会从 256px 弹到用户上次的宽度。
  useLayoutEffect(() => {
    const px = initial.collapsed ? WIDTH_ICON : initial.width
    document.documentElement.style.setProperty('--shell-width', `${px}px`)
  }, [initial.width, initial.collapsed])

  // 上次是收起的，这一屏也收起。Panel 自己记得展开时的宽度，但我们仍用
  // 存下来的那个数去展开——跨刷新之后库没有记忆，只有我们有。
  useLayoutEffect(() => {
    if (isMobile || restored.current) return
    restored.current = true
    if (!initial.collapsed) return
    const panel = panelRef.current
    if (!panel) return
    panel.collapse()
    if (!panel.isCollapsed()) panel.collapse()
  }, [isMobile, initial.collapsed, panelRef])
}
