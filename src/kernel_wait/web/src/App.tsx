/*
 * 组合根：唯一同时知道壳与页面的地方。页面清单由 registry 收集，这里把它写成侧栏的导航节点、把当前页的标题交给壳
 * （reui-poc 的 page-contributions：壳不认识页面，路由也由这里注入 slug 清单）。
 *
 * WatchProvider 包在壳外面：页面之间切换时整页仍是同一条观察流，每一页持有自己看的对象（看板、各个 kernel）；
 * 两页都要的 kernel 名单（目录）在这里持有一次。
 */
import { WatchProvider } from '@/components/live/watching'
import { KernelNamesProvider } from '@/biz/kernel-names-provider'
import { FALLBACK_SLUG, PAGES, pageOf } from '@/pages/registry'
import { SettingsProvider } from '@/settings/provider'
import { AppShell } from '@/shell/app-shell'
import { ShellNavItem } from '@/shell/nav-item'
import { PageContext } from '@/shell/page-context'
import { useHashRoute } from '@/shell/use-hash-route'

const SLUGS = PAGES.map((page) => page.slug)

/** 壳把名字写进侧栏头与页签标题，收起侧栏时开合按钮里画这个标记。 */
const BRAND = {
  name: 'kernel-wait',
  mark: (
    <span className="bg-foreground text-background flex size-7 items-center justify-center rounded-md font-mono text-sm font-semibold">
      K
    </span>
  ),
}

export default function App() {
  const route = useHashRoute(SLUGS, FALLBACK_SLUG)
  const current = pageOf(route)

  return (
    <SettingsProvider>
      {/* 命令的署名：坐在这块屏幕前的是小亮（Hypermorph 的 ui-projection-caller；署名用来区分，不用来担保）。 */}
      <WatchProvider caller="小亮">
        <KernelNamesProvider>
          <AppShell
            brand={BRAND}
            pageTitle={current.meta.zh}
            navigation={PAGES.map(({ slug, meta }) => (
              <ShellNavItem
                key={slug}
                label={meta.zh}
                icon={meta.icon}
                href={`#/${slug}`}
                current={current.slug === slug}
              />
            ))}
          >
            <PageContext.Provider value={current.meta}>
              <current.Component />
            </PageContext.Provider>
          </AppShell>
        </KernelNamesProvider>
      </WatchProvider>
    </SettingsProvider>
  )
}
