import type { FallbackProps } from 'react-error-boundary'

import { Button } from '@/components/ui/button'

import { PageBody, PageHeader } from './page-chrome'

/**
 * 一页渲染时抛错，换下的是这一页：侧栏、页头与地址照常，换一页或重试就回来。
 * 组合根用 react-error-boundary 把它包在每一页外面（showhouse 的 02 号书 :ref:`异常的三种去处`）。
 *
 * 开发时多给一段调用栈：错误也已经由 React 打进控制台（错误对象与出错的组件名），这里省得去翻。
 */
export function PageError({ error, resetErrorBoundary }: FallbackProps) {
  const message = error instanceof Error ? error.message : String(error)
  return (
    <>
      <PageHeader />
      <PageBody className="space-y-4">
        <div role="alert" className="space-y-4 rounded-xl border p-4 text-sm">
          <p className="font-medium">这一页出错了</p>
          <p className="text-muted-foreground break-words">{message}</p>
          {import.meta.env.DEV && error instanceof Error && error.stack && (
            <pre className="bg-muted max-h-64 overflow-auto rounded-md p-3 text-xs">
              {error.stack}
            </pre>
          )}
          <Button variant="outline" size="sm" onClick={resetErrorBoundary}>
            重试
          </Button>
        </div>
      </PageBody>
    </>
  )
}
