import { useEffect, useRef, useState, type CSSProperties, type ReactNode, type Ref } from 'react'

import { ResizableHandle, ResizablePanel, ResizablePanelGroup } from '@/components/ui/resizable'
import { SidebarProvider } from '@/components/ui/sidebar'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useIsMobile } from '@/hooks/use-mobile'

import { AppSidebar } from './app-sidebar'
import type { ShellBrand } from './contribution'
import { ShellMotion } from './motion'
import { CONTENT_MIN, WIDTH_ICON, WIDTH_MAX, loadShellPrefs } from './shell-prefs'
import { useShellGeometry } from './use-shell-geometry'

type Props = {
  brand: ShellBrand
  /** SidebarMenu 的列表项；ShellNavItem 自带 li，其他内容须用 SidebarMenuItem 包裹。 */
  navigation: ReactNode
  /** 当前视图的标题可以属于某个导航项下的详情页。 */
  pageTitle: string
  /** 侧栏底部那一格：应用的环境事实。 */
  footer?: ReactNode
  /** 侧栏最底下、主题那一行下面：应用自己的操作，一个一行，用 ShellAction。 */
  actions?: ReactNode
  /** 内容列右下角浮出来的，用 Notices；不给就没有。 */
  notices?: ReactNode
  /** 内容列最底下的一条，用 StatusBar；不给就不画，内容列占到底。 */
  statusBar?: ReactNode
  children: ReactNode
}

/**
 * --sidebar-width 转接 --shell-width：那个值由 React 之外写入（拖拽每帧、首帧一次），所以拖拽时整棵壳不重渲染。
 * Panel 管几何，shadcn 管长相。窄屏的侧栏是抽屉，宽度归 shadcn 自己，不转接。
 */
const SIDEBAR_WIDTHS = {
  '--sidebar-width': 'var(--shell-width)',
  '--sidebar-width-icon': `${WIDTH_ICON}px`,
} as CSSProperties

function useDocumentTitle(title: string) {
  useEffect(() => {
    document.title = title
  }, [title])
}

/**
 * 壳：侧栏、可拖拽的分栏与内容列。
 *
 * 它不知道有哪些页面，也不知道页面里有什么——导航节点与当前标题由组合根注入（showhouse 的 02 号书 :ref:`导航插槽`）；
 * 应用叫什么、底部那一格写什么，也由组合根注入，拷走壳的应用不改这里。
 * 几何（宽度、收起、拖拽、持久化）在 useShellGeometry 里；这里只把它装配成两个版面：窄屏是抽屉，宽屏是分栏。
 * 两个版面是同一棵树：变的只有正文的兄弟，正文那一栏的祖先链不变（showhouse 的 02 号书 :ref:`侧栏的几何`），
 * 视口跨过断点时页面不重挂。页面作为 children 也在 ShellMotion 里，共用壳的动效设定。
 */
export function AppShell({
  brand,
  navigation,
  pageTitle,
  footer,
  actions,
  notices,
  statusBar,
  children,
}: Props) {
  const isMobile = useIsMobile()
  const contentRef = useRef<HTMLElement>(null)
  const [initial] = useState(loadShellPrefs)
  const geometry = useShellGeometry({ isMobile, initial })

  useDocumentTitle(`${pageTitle} · ${brand.name}`)

  const body = (
    <ContentColumn ref={contentRef} notices={notices} statusBar={statusBar}>
      {children}
    </ContentColumn>
  )
  const sidebar = (
    <AppSidebar
      brand={brand}
      navigation={navigation}
      width={geometry.width}
      footer={footer}
      actions={actions}
      // 页面切换会替换页头按钮；交给 Base UI 在关闭时读取当前节点，而非记住打开时的旧节点。
      finalFocus={() =>
        contentRef.current?.querySelector<HTMLButtonElement>('[data-sidebar="trigger"]') ?? false
      }
    />
  )

  return (
    <ShellMotion>
      <TooltipProvider>
        <SidebarProvider
          open={geometry.open}
          onOpenChange={geometry.handleOpenChange}
          style={isMobile ? undefined : SIDEBAR_WIDTHS}
        >
          {/*
            条件兄弟各占一个固定的位置（false 也占位）：分栏组与正文那一栏的位置在两种版面下都不变。
            窄屏的抽屉经 Sheet 画在 portal 里，不占这一行的宽度。
          */}
          {isMobile && sidebar}
          <ResizablePanelGroup
            orientation="horizontal"
            className="min-h-svh"
            onLayoutChanged={geometry.endDrag}
          >
            {!isMobile && (
              <>
                <ResizablePanel
                  id="sidebar"
                  panelRef={geometry.panelRef}
                  defaultSize={initial.collapsed ? WIDTH_ICON : initial.width}
                  minSize={geometry.minSize}
                  maxSize={WIDTH_MAX}
                  collapsible
                  collapsedSize={WIDTH_ICON}
                  groupResizeBehavior="preserve-pixel-size"
                  onResize={geometry.onResize}
                >
                  {sidebar}
                </ResizablePanel>
                <SeamHandle geometry={geometry} />
              </>
            )}
            {/*
              正文的地板：默认字号下、默认行宽的一行字加内边距。侧栏的上限由它推出来。
              窄屏时分栏组里只剩这一栏，铺满整行，地板不适用。
            */}
            <ResizablePanel id="page" minSize={isMobile ? undefined : CONTENT_MIN}>
              {body}
            </ResizablePanel>
          </ResizablePanelGroup>
        </SidebarProvider>
      </TooltipProvider>
    </ShellMotion>
  )
}

/*
  内容列：滚动归 main，不归窗口。

  壳锁成一屏（这一栏的 h-svh），所以文档本身永远不滚——这正是应用外壳与
  网页的区别：窗口边框不动，滚的是内容列。顺带换来两件事：页头的 sticky
  相对的是这一列而不是整个文档；滚动条固定在内容列右边，不压着侧栏。

  app-scroll 管两件事：scrollbar-gutter: stable（短页与长页之间不横向跳），
  以及容器悬停时滚动条变深——标准属性没法单独悬停滑块。

  relative 让 main 成为正文里绝对定位后代的包含块（sr-only 的读屏文字就是）。
  main 不定位时，它们的包含块一路找到视口，内容列的滚动裁不住，正文一长过
  视口就撑高文档，文档长出自己的滚动条、把内容列挤窄。见 showhouse 的 02 号书 :ref:`滚动归属`。

  竖着排成一列：内容再短，选中条也沉在这一列的底边（showhouse 的 02 号书 :ref:`选中几条一起做`）。各块照自己的高，不压扁。

  ref 交给 AppShell：页头属于页面，窄屏抽屉关闭时从这一列里找当前页头的触发器
  （showhouse 的 02 号书 :ref:`窄屏抽屉的焦点返回`）。
*/
function ContentColumn({
  ref,
  notices,
  statusBar,
  children,
}: {
  ref: Ref<HTMLElement>
  notices?: ReactNode
  statusBar?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="group/column bg-background flex h-svh min-w-0 flex-col">
      <main
        ref={ref}
        id="content"
        className="app-scroll relative flex min-w-0 flex-1 flex-col overflow-y-auto *:shrink-0"
      >
        {children}
      </main>
      {/* 不占高的一层，隔在正文与状态栏之间：浮出来的从这里往上长，不用算状态栏多高、侧栏多宽。盖得住吸顶的页头，盖不住对话框。 */}
      {notices && (
        // 选中条浮着时让到它上面：它占着底边的 1rem 到 4rem（page-chrome.tsx 的 SelectionBar）。
        <div className="relative z-20 h-0 transition-transform duration-(--dur-move) group-has-data-[slot=selection-bar]/column:-translate-y-15">
          {notices}
        </div>
      )}
      {/* 在 main 外面：它与在看哪一页无关，正文滚动时也不动。 */}
      {statusBar}
    </div>
  )
}

/*
  接缝：桌面分栏里侧栏与正文之间那一条。

  shadcn 的 handle 本体就是那条 1px 的线，而量下来命中区确实只有
  1px（库的 resizeTargetMinimumSize 默认值并没有把它撑开）。所以把
  本体改成 8px 的透明带，线交给 ::after——命中区 8px，线仍是 1px，
  而且悬停只换颜色，几何不动。按下指针或分隔条的尺寸键时，正在进行的开合动画让位给人手。
*/
function SeamHandle({
  geometry,
}: {
  geometry: Pick<ReturnType<typeof useShellGeometry>, 'beginDrag' | 'stopMotion' | 'resetWidth'>
}) {
  return (
    <ResizableHandle
      aria-label="调整侧栏宽度"
      onPointerDown={geometry.beginDrag}
      onKeyDownCapture={(event) => {
        if (['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Enter'].includes(event.key)) {
          geometry.stopMotion()
        }
      }}
      onDoubleClick={geometry.resetWidth}
      className="w-2 bg-transparent transition-colors after:w-px after:bg-border hover:after:bg-ring focus-visible:ring-2 focus-visible:ring-offset-2"
    />
  )
}
