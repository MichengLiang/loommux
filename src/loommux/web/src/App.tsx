/*
 * 组合根：唯一同时知道壳与页面的地方。页面清单由 registry 收集，这里把它写成侧栏的导航节点、把当前页的标题交给壳
 * （showhouse 的 02 号书《导航插槽》：壳不认识页面，路由也由这里注入清单）。
 *
 * WatchProvider 包在壳外面：页面之间切换时整页仍是同一条观察流，每一页持有自己看的对象（看板、各个 kernel）；
 * kernel 名单（目录）也由要它的页面自己持有。
 */
import type { ComponentProps } from 'react'
import { ErrorBoundary } from 'react-error-boundary'

import { useBoard } from '@/biz/board'
import { WatchProvider } from '@/components/live/watching'
import { DaemonStatus } from '@/daemon-status'
import { FALLBACK_SLUG, PAGES, ROUTES, viewOf } from '@/pages/registry'
import { SettingsProvider } from '@/settings/provider'
import { AppShell } from '@/shell/app-shell'
import { ShellNavItem } from '@/shell/nav-item'
import { PageContext, ParamsContext } from '@/shell/page-context'
import { PageError } from '@/shell/page-error'
import { addressOf, useHashRoute } from '@/shell/use-hash-route'

/** 壳把名字写进侧栏头与页签标题，收起侧栏时开合按钮里画这个标记。 */
const BRAND = {
  name: 'loommux',
  mark: (
    <span className="bg-foreground text-background flex size-7 items-center justify-center rounded-md font-mono text-sm font-semibold">
      K
    </span>
  ),
}

/**
 * 壳，连同标签页上的名字：一台 kernel 的页面写号与描述，与列表里同一个写法；描述还没到时先写号。描述在看板上，看板每轮都变，所以
 * 只有这一层跟着重画：页面与导航由 App 建好交进来，它们没有变。
 */
function Shell({
  kernel,
  pageTitle,
  ...shell
}: ComponentProps<typeof AppShell> & { kernel: string | undefined }) {
  const description = useBoard().rows?.get(kernel ?? '')?.description
  return <AppShell pageTitle={[pageTitle, description].filter(Boolean).join(' ')} {...shell} />
}

export default function App() {
  const route = useHashRoute(ROUTES, FALLBACK_SLUG)
  const view = viewOf(route, addressOf)
  const record = Object.values(route.params).join('/')

  return (
    <SettingsProvider>
      {/* 命令的署名：坐在这块屏幕前的是小亮（Hypermorph 的 ui-projection-caller）。 */}
      <WatchProvider caller="小亮">
        <Shell
          kernel={view.owner === 'kernels' ? route.params.id : undefined}
          brand={BRAND}
          pageTitle={view.tabTitle}
          statusBar={<DaemonStatus />}
          navigation={PAGES.map(({ slug, meta }) => (
            <ShellNavItem
              key={slug}
              label={meta.title}
              icon={meta.icon}
              href={`#/${slug}`}
              current={view.owner === slug}
            />
          ))}
        >
          <PageContext.Provider value={view.page}>
            <ParamsContext.Provider value={route.params}>
              {/* 出错的是这一页：侧栏与地址照常；换一页、换一条记录或点重试，边界复位。 */}
              <ErrorBoundary FallbackComponent={PageError} resetKeys={[route.pattern, record]}>
                <view.Component key={view.identity} />
              </ErrorBoundary>
            </ParamsContext.Provider>
          </PageContext.Provider>
        </Shell>
      </WatchProvider>
    </SettingsProvider>
  )
}
