import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { usePanelCallbackRef, type PanelImperativeHandle } from 'react-resizable-panels'

import {
  WIDTH_DEFAULT,
  WIDTH_ICON,
  WIDTH_MIN,
  saveShellPrefs,
  type ShellPrefs,
} from './shell-prefs'
import { useDragFlag } from './use-drag-flag'
import { splitWidth, usePanelMotion } from './use-panel-motion'

/**
 * 壳的几何：宽度、收起态、拖拽与开合的接线。
 *
 * 改拖拽手感、持久化与边界判定都只碰这个文件，改页面装配只碰 AppShell。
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

    拖拽时它每帧都在变，页面内容不该跟着重渲染。所以这里只在首帧读一次，之后一律走 DOM 与 localStorage。
    open 表达用户的最新目标，立即更新；动画位置留在 MotionValue，不等待画面落定才接受下一次操作。
  */
  const [open, setOpen] = useState(() => !initial.collapsed)
  const saved = useRef<ShellPrefs>(initial)
  const { panelRef, panel, attachPanel } = usePanelHandle()

  const remember = useCallback((patch: Partial<ShellPrefs>) => {
    const next = { ...saved.current, ...patch }
    if (next.width === saved.current.width && next.collapsed === saved.current.collapsed) return
    saved.current = next
    saveShellPrefs(next)
  }, [])

  const beginDrag = useDragFlag()

  const motion = usePanelMotion(panelRef, initial.collapsed ? WIDTH_ICON : initial.width)

  useRestoredShell({ isMobile, initial, saved, panel, motion })

  // 拖拽从此刻的宽度接手：正在进行的开合动画先停下，不与指针抢同一个 Panel。
  const beginDragAndStop = useCallback(() => {
    motion.stop()
    beginDrag()
  }, [beginDrag, motion])

  const onResize = useCallback(
    (size: { inPixels: number }) => {
      /*
        库按 APG 报的是占整组的百分比，读屏软件念出来是一个没有单位的数；用户调的是像素，补上像素值。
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
    (layout: Record<string, number>, meta: { isUserInteraction?: boolean }) => {
      if (!meta?.isUserInteraction) return
      const percent = layout.sidebar
      if (percent === undefined) return
      // 按键的那一刻页面还没有重新画，getSize() 交回的是按之前的像素，记下的就总慢一步；所以从新的布局换算。
      const size = (percent / 100) * splitWidth()
      const interrupted = motion.minSize === WIDTH_ICON
      const collapsed = size < (WIDTH_ICON + WIDTH_MIN) / 2
      const px = collapsed ? WIDTH_ICON : Math.max(WIDTH_MIN, size)
      if (interrupted) {
        motion.restoreConstraints()
        if (Math.abs(px - size) > 0.5) panelRef.current?.resize(px)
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
    panelRef: attachPanel,
    minSize: motion.minSize,
    beginDrag: beginDragAndStop,
    stopMotion: motion.stop,
    endDrag,
    onResize,
    handleOpenChange,
    resetWidth,
  }
}

/** 侧栏那一栏的句柄：panelRef 给事件与动画现读，panel 是同一个，随挂上与拆下重新渲染。 */
function usePanelHandle() {
  const panelRef = useRef<PanelImperativeHandle | null>(null)
  const [panel, setPanel] = usePanelCallbackRef()
  const attachPanel = useCallback(
    (handle: PanelImperativeHandle | null) => {
      panelRef.current = handle
      setPanel(handle)
    },
    [setPanel],
  )
  return { panelRef, panel, attachPanel }
}

/**
 * 侧栏那一栏照记着的样子摆：装上时一次，此后窗口每变一次宽窄又一次。窄屏的侧栏是抽屉，这一栏那时不在。
 */
function useRestoredShell({
  isMobile,
  initial,
  saved,
  panel,
  motion: { width, running },
}: {
  isMobile: boolean
  initial: ShellPrefs
  saved: RefObject<ShellPrefs>
  /** 状态，不是 ref：装上以后分栏组要再渲染一次才登记它，登记以前摆不了，等的就是那一次。 */
  panel: PanelImperativeHandle | null
  motion: Pick<ReturnType<typeof usePanelMotion>, 'width' | 'running'>
}) {
  // 首帧就要拿到宽度：晚一帧，侧栏就会从 256px 弹到用户上次的宽度。
  useLayoutEffect(() => {
    const px = initial.collapsed ? WIDTH_ICON : initial.width
    document.documentElement.style.setProperty('--shell-width', `${px}px`)
  }, [initial.width, initial.collapsed])

  /*
    收起的照样收起，展开的照存下来的像素摆。不靠库的记忆：跨刷新之后它没有；从窄屏放大回来时，它照拆掉以前某个窗口
    宽度下的百分比恢复，256px 在 1920 宽时是 13.3%，窗口回到 1440 就成了 192px。

    只在装上时摆一次不够：人拖窗口是一点点变宽的，刚过断点时正文的地板把侧栏压窄，库就把压窄的当成原来的宽度。
  */
  useLayoutEffect(() => {
    // 窄屏打开时，第一帧还当作宽屏：这一栏刚挂上就拆掉，panel 晚一次渲染才变回 null。
    if (isMobile || !panel) return
    const arrange = () => {
      if (saved.current.collapsed) {
        panel.collapse()
        if (!panel.isCollapsed()) panel.collapse()
        return
      }
      panel.resize(saved.current.width)
      width.jump(panel.getSize().inPixels)
    }
    arrange()
    const follow = new ResizeObserver(() => {
      // 正在进行的开合动画自己会让着窗口。
      if (!running.current) arrange()
    })
    follow.observe(document.querySelector('[data-slot="resizable-panel-group"]')!)
    return () => follow.disconnect()
  }, [isMobile, panel, saved, width, running])
}
