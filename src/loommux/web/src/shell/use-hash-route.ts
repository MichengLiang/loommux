import { useEffect, useState } from 'react'

/** 地址对上的路由：模式（`runs/$id`）与 `$` 段取到的参数。 */
export type HashRoute = { pattern: string; params: Readonly<Record<string, string>> }

/** 一个模式对不对得上这串路径：段数相同，`$` 段收任意非空的值，其余逐字相等。 */
function matchOne(pattern: string, parts: readonly string[]): HashRoute | null {
  const segments = pattern.split('/')
  if (segments.length !== parts.length) return null
  const params: Record<string, string> = {}
  for (const [i, segment] of segments.entries()) {
    if (segment.startsWith('$') && parts[i] !== '') {
      const value = decoded(parts[i])
      if (value === null) return null
      params[segment.slice(1)] = value
    } else if (segment !== parts[i]) return null
  }
  return { pattern, params }
}

/** 地址是人能手改的：`%E0` 这样的坏编码让 decodeURIComponent 抛错，当作认不出的地址，不让渲染抛出去。 */
function decoded(part: string): string | null {
  try {
    return decodeURIComponent(part)
  } catch {
    return null
  }
}

/** `#/runs/run-8f2a` → `{ pattern: 'runs/$id', params: { id: 'run-8f2a' } }`；认不出的为 null。 */
function match(patterns: readonly string[]): HashRoute | null {
  const parts = window.location.hash.replace(/^#\/?/, '').split('/')
  for (const pattern of patterns) {
    const route = matchOne(pattern, parts)
    if (route) return route
  }
  return null
}

/** 认不出的地址画第一页。只读地址栏，不改它：渲染要保持纯（React 文档《Keeping Components Pure》）。 */
function routeOf(patterns: readonly string[], fallback: string): HashRoute {
  return match(patterns) ?? { pattern: fallback, params: {} }
}

/**
 * 认不出的地址，地址栏也改成第一页：页面在说一套、地址栏在说另一套时，复制出去就是一条会骗人的链接。
 * 用 replaceState 而不是 pushState：修正不是一次导航，不多一条历史。它改的是渲染之外的东西，所以在 effect 里调。
 */
function normalize(patterns: readonly string[], fallback: string) {
  if (!match(patterns)) history.replaceState(null, '', `#/${fallback}`)
}

/**
 * 只认 hash 的路由。这一层要的是「链接能发给别人、刷新不丢」，不是嵌套路由与 loader；
 * 模式里 `$` 开头的段是参数（详情页，例如 `runs/$id`）。
 *
 * 这里没有 `go()`：导航由 `<a href="#/slug">` 完成，浏览器自己改 hash、自己
 * 维护历史；组件只负责听懂 hashchange。多一个程序化跳转入口，就多一处可以和
 * 链接行为不一致的地方。
 */
export function useHashRoute(patterns: readonly string[], fallback: string): HashRoute {
  const [route, setRoute] = useState(() => routeOf(patterns, fallback))

  useEffect(() => {
    normalize(patterns, fallback)
    const sync = () => {
      normalize(patterns, fallback)
      setRoute(routeOf(patterns, fallback))
      /*
        换页等于换内容：停在上一页的滚动深度上，读者会以为新页面是空的。
        滚的是内容列（#content），不是窗口——壳把整页锁成一屏之后，window
        的 scrollTop 恒为 0，对它调用 scrollTo 是无声的空操作。
      */
      document.getElementById('content')?.scrollTo({ top: 0 })
    }
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [patterns, fallback])

  return route
}
