/* 写一格、选一个 kernel、交并等：程序里给 cell() 的那几样，这里都写在格子头里。 */
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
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
        {/*
          原生 <select> 的弹层由浏览器画，CSS 够不到，所以它一直是系统那副样子；换成 Select 组件之后，
          弹层也是这一套的表面与间距。

          label 的 htmlFor 到不了 trigger：trigger 是 button，不是 labelable 元素。用 aria-labelledby
          把可见的那行字接成它的名字——可见文本与可访问名字是同一句，改文案只改一处；aria-label 会让
          同一句话在代码里存在两份，早晚改成只有一个。
        */}
        <Label id="agent-kernel-label">kernel</Label>
        <Select value={kernel ?? ''} onValueChange={(value) => value !== null && onKernel(value)}>
          <SelectTrigger aria-labelledby="agent-kernel-label" className="font-mono">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {names.map((name) => (
              <SelectItem key={name} value={name}>
                {name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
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
