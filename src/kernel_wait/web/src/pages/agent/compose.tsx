/* 写一格、选一个 kernel、交并等：程序里给 cell() 的那几样，这里都写在格子头里。 */
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import type { Door } from '@/biz/door'

const HEADER = '%%kernel_wait --full-output --wait 60 --silence 20 --watch NAME'

export function Compose({
  names,
  kernel,
  onKernel,
  source,
  onSource,
  door,
}: {
  names: readonly string[]
  kernel: string | null
  onKernel: (name: string) => void
  source: string
  onSource: (source: string) => void
  door: Door
}) {
  const ready = kernel !== null && source.trim() !== '' && door.waiting === null
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <Label htmlFor="agent-kernel">kernel</Label>
        <select
          id="agent-kernel"
          className="border-input bg-background h-8 rounded-md border px-2 font-mono text-sm"
          value={kernel ?? ''}
          onChange={(event) => onKernel(event.target.value)}
        >
          {names.map((name) => (
            <option key={name}>{name}</option>
          ))}
        </select>
      </div>
      <Label htmlFor="agent-source">代码</Label>
      <Textarea
        id="agent-source"
        className="min-h-40 font-mono text-sm"
        spellCheck={false}
        value={source}
        onChange={(event) => onSource(event.target.value)}
        aria-describedby="agent-header"
      />
      <p id="agent-header" className="text-muted-foreground text-xs">
        第一行可以写格子头，和 Agent 写的一样：<code className="font-mono">{HEADER}</code>
      </p>
      <div className="flex flex-wrap gap-2">
        <Button disabled={!ready} onClick={() => kernel && door.ask(kernel, 'cell', source)}>
          {door.waiting === 'cell' ? '在等这一格…' : '交一格并等'}
        </Button>
        <Button
          variant="outline"
          disabled={!ready}
          onClick={() => kernel && door.ask(kernel, 'look', source)}
        >
          {door.waiting === 'look' ? '在等这一眼…' : '看一眼并等'}
        </Button>
        {door.waiting === null ? null : (
          <Button variant="ghost" onClick={door.leave}>
            不等了
          </Button>
        )}
      </div>
    </div>
  )
}
