import { useEffect, useState } from 'react'

/** `#/stack` → 'stack'；认不出的片段一律回落到第一页，不留空白屏。 */
function read(slugs: readonly string[], fallback: string): string {
  const raw = window.location.hash.replace(/^#\/?/, '')
  return slugs.includes(raw) ? raw : fallback
}

/**
 * 认不出的片段会被回落到第一页，但 URL 还留着那个坏片段——页面在说一套，
 * 地址栏在说另一套，复制出去就是一条会骗人的链接。这里把它改掉，
 * 用 replaceState 而不是 pushState：修正不是一次导航，别多一条历史。
 */
function normalize(slugs: readonly string[], fallback: string) {
  const raw = window.location.hash.replace(/^#\/?/, '')
  if (!slugs.includes(raw)) {
    history.replaceState(null, '', `#/${fallback}`)
  }
}

/**
 * 20 行的路由。只用 hash，因为这一层要的是「链接能发给别人、刷新不丢」，
 * 不是嵌套路由与 loader；引一个路由库会把注意力从工作台本身挪开。
 *
 * 这里没有 `go()`：导航由 `<a href="#/slug">` 完成，浏览器自己改 hash、自己
 * 维护历史；组件只负责听懂 hashchange。多一个程序化跳转入口，就多一处可以和
 * 链接行为不一致的地方。
 */
export function useHashRoute(slugs: readonly string[], fallback: string): string {
  const [slug, setSlug] = useState(() => read(slugs, fallback))

  useEffect(() => {
    normalize(slugs, fallback)
    const sync = () => {
      normalize(slugs, fallback)
      setSlug(read(slugs, fallback))
      /*
        换页等于换内容：停在上一页的滚动深度上，读者会以为新页面是空的。
        滚的是内容列（#content），不是窗口——壳把整页锁成一屏之后，window
        的 scrollTop 恒为 0，对它调用 scrollTo 是无声的空操作。
      */
      document.getElementById('content')?.scrollTo({ top: 0 })
    }
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [slugs, fallback])

  return slug
}
