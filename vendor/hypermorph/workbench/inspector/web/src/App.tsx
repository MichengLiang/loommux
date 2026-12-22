/*
 * 组合根：唯一同时知道壳与页面的地方。页面清单由 registry 收集，这里装配成导航节点与当前页标题交给壳，连同检查器
 * 自己的名字、那朵花与侧栏底部那一格（showhouse 的 02 号书《应用交给壳的事实》）；壳的文件一字不改。
 *
 * 检查器挂在哪里：打包后的脚本与 index.html 在同一个目录（vite 的 assetsDir 是 '.'），这个目录就是挂载点。
 * 对象协议与页面同源、同一挂载点，所以它也是协议的 baseUrl；挂在根路径时是空串。页面地址是 hash，
 * 不随挂载点变，路由不必知道它；对象页上打开的面板也写在 hash 里（route.ts）。
 *
 * 侧栏：页面项，“对象”下面挂着宿主里开着的对象（directory.tsx）；底部那一格是操作者这一侧——这一页的署名与
 * 观察流（docs/explanation/matching/inspector.rst 的“东西各放在哪里”）。
 */
import { ErrorBoundary } from 'react-error-boundary'

import { ConnectionIdentity } from '@/connection-identity'
import { WatchProvider } from '@/components/live/watching'
import { MumianMark } from '@/components/mumian-mark'
import { ObjectDirectory } from '@/directory'
import { Observation } from '@/observation'
import { FALLBACK_SLUG, PAGES, viewOf } from '@/pages/registry'
import { configureRoute, objectsHash, openedObjects, useRoute } from '@/route'
import { SettingsProvider } from '@/settings/provider'
import { AppShell } from '@/shell/app-shell'
import { ShellNavItem } from '@/shell/nav-item'
import { PageContext } from '@/shell/page-context'
import { PageError } from '@/shell/page-error'
import { addressOf } from '@/shell/use-hash-route'

const BASE = new URL('.', import.meta.url).pathname.replace(/\/$/, '')
// 署名属于这一页的连接：换 URL 整页加载，不能在仍持有观察与描述的 Provider 上悄悄换人。
const CALLER = new URLSearchParams(window.location.search).get('caller')

const SLUGS = PAGES.map((page) => page.slug)
configureRoute(SLUGS, FALLBACK_SLUG)

const BRAND = { name: 'Hypermorph 工作台', mark: <MumianMark className="size-6" /> }

export default function App() {
  const route = useRoute()
  // 检查器没有详情页，用不上回到上一级的地址；路由是自己的（route.ts），这里照壳的形状交给它。
  const view = viewOf({ pattern: route.slug, params: {} }, addressOf)

  return (
    <SettingsProvider>
      <WatchProvider baseUrl={BASE} caller={CALLER}>
        <AppShell
          brand={BRAND}
          pageTitle={view.tabTitle}
          navigation={PAGES.map(({ slug, meta }) => [
            <ShellNavItem
              key={slug}
              label={meta.title}
              icon={meta.icon}
              href={slug === 'objects' ? objectsHash() : `#/${slug}`}
              current={view.owner === slug}
            />,
            slug === 'objects' && <ObjectDirectory key="directory" open={openedObjects()} />,
          ])}
          footer={
            <>
              <ConnectionIdentity />
              <Observation />
            </>
          }
        >
          <PageContext.Provider value={view.page}>
            {/* 出错的是这一页：侧栏、页头与地址照常，换一页或点重试，边界复位。 */}
            <ErrorBoundary FallbackComponent={PageError} resetKeys={[route.slug]}>
              <view.Component />
            </ErrorBoundary>
          </PageContext.Provider>
        </AppShell>
      </WatchProvider>
    </SettingsProvider>
  )
}
