/* Kernel 列表：一眼看完有哪几台、各在做什么、哪台在忙或占得多（docs/explanation/pages.rst 的“Kernel 列表”）。 */
import { useRef } from 'react'

import { useBoard } from '@/biz/board'
import { matches, word } from '@/biz/find'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { PageBody, PageHeader } from '@/shell/page-chrome'
import { useQueryState } from '@/shell/use-hash-route'

import { Create } from './create'
import { compare, useSort } from './order'
import { RecycleSelected } from './recycle-selected'
import { KernelTable } from './table'
import { Tidy } from './tidy'
import { useSelection } from './use-selection'

export default function Page() {
  const { field, rows, runtime } = useBoard()
  const [asked, setQuery] = useQueryState('q')
  const query = asked ?? ''
  const { sort, choose } = useSort()
  const selection = useSelection(rows, runtime)
  const table = useRef<HTMLDivElement>(null)
  const entries = [...(rows ?? [])]
    .filter(([id, row]) => matches(id, row.description, query))
    .sort((left, right) => compare(left, right, sort))

  return (
    <>
      <PageHeader
        actions={
          <>
            <Input
              type="search"
              aria-label="搜索 Kernel：号或描述"
              placeholder="搜索"
              value={query}
              onChange={(event) => setQuery(event.target.value || null)}
              className="h-8 min-w-0 shrink sm:w-48"
            />
            {/* 这两个不随表走：收掉最后一台、建好第一台时表换了样子，开着的对话框还在。 */}
            <Tidy rows={rows} />
            <Create rows={rows} />
          </>
        }
      />
      <PageBody>
        {rows === undefined ? (
          <Skeleton className="h-64 rounded-lg" />
        ) : (
          <KernelTable
            ref={table}
            entries={entries}
            shape={field?.shape}
            sort={sort}
            onSort={choose}
            selection={selection}
            empty={
              rows.size === 0 ? (
                '还没有 Kernel，点右上角的“新建”开始第一台。'
              ) : (
                <>
                  {`没有号或描述里带“${word(query)}”的 Kernel`}
                  <Button variant="outline" size="sm" onClick={() => setQuery(null)}>
                    清除搜索
                  </Button>
                </>
              )
            }
          />
        )}
      </PageBody>
      {rows !== undefined && (
        <RecycleSelected
          rows={rows}
          selection={selection}
          focusAfter={() =>
            table.current?.querySelector<HTMLElement>('thead [role="checkbox"]') ?? null
          }
        />
      )}
    </>
  )
}
