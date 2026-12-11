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
import { useBoard } from '@/biz/board'
import type { Door } from '@/biz/door'
import { memberOf, said } from '@/biz/view'

const HEADER = '%%loommux --full-output --wait 60 --silence 20 --watch NAME'

/**
 * 选一个 kernel：每一项写着它的描述与此刻的状态（看板的投影）。
 *
 * 只显示，不预判：busy 时能不能 look 由 kernel 的守卫说——能交一格与能看一眼不是同一条规则，页面自己判就是写第二份。
 * 触发器里也写描述：草稿记着上次选的号，守护者重启以后号从 1 重新数，同一个号可能已经是另一台，只看号认不出来。
 */
function Picker({
  ids,
  kernel,
  onKernel,
}: {
  ids: readonly string[]
  kernel: string | null
  onKernel: (id: string) => void
}) {
  const { field: kernels, rows } = useBoard()
  return (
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
        <SelectTrigger aria-labelledby="agent-kernel-label" className="max-w-96">
          <SelectValue>
            {(value: string) => (
              <>
                <span className="font-mono">{value}</span>
                <span className="truncate">{rows?.get(value)?.description}</span>
              </>
            )}
          </SelectValue>
        </SelectTrigger>
        {/*
          弹层默认与触发器一样窄，放不下描述与状态：给它一个够放一句描述的最小宽度。描述的上限是定宽，
          不靠收缩：壳的 SelectItem 把内容包在 shrink-0 的 ItemText 里，长描述只会把状态挤出框外。384px 扣去内边距与勾的位置
          约 338px，号与状态连间距约 80px，描述 240px 以内。
        */}
        <SelectContent className="min-w-96">
          {ids.map((id) => {
            const row = rows?.get(id)
            return (
              <SelectItem key={id} value={id} label={id}>
                <span className="flex w-full items-center justify-between gap-3">
                  <span className="flex items-baseline gap-2">
                    <span className="font-mono">{id}</span>
                    {row === undefined ? null : (
                      <span className="max-w-60 truncate" title={row.description}>
                        {row.description}
                      </span>
                    )}
                  </span>
                  {row === undefined ? null : (
                    <span className="text-muted-foreground shrink-0">
                      {said(memberOf(kernels?.shape, 'status'), row.status)}
                    </span>
                  )}
                </span>
              </SelectItem>
            )
          })}
        </SelectContent>
      </Select>
    </div>
  )
}

export function Compose({
  ids,
  kernel,
  onKernel,
  source,
  onSource,
  door,
}: {
  ids: readonly string[]
  kernel: string | null
  onKernel: (id: string) => void
  source: string
  onSource: (source: string) => void
  door: Door
}) {
  const ready = kernel !== null && source.trim() !== '' && door.waiting === null
  // 组与组 20px，组内 6px：靠近原则管的是「谁和谁是一件事」，不是审美。
  return (
    <div className="space-y-5">
      <Picker ids={ids} kernel={kernel} onKernel={onKernel} />
      <div className="space-y-1.5">
        <Label htmlFor="agent-source">代码</Label>
        <Textarea
          id="agent-source"
          className="min-h-[18rem] font-mono text-sm"
          spellCheck={false}
          value={source}
          onChange={(event) => onSource(event.target.value)}
          aria-describedby="agent-header"
        />
        {/*
          说明与命令分两行：挤在一句里时，中文占了约 300px，剩下的宽度放不下那 60 来个字符，
          浏览器就在连字符处把 --wait 拆成两半，看起来像打错了。命令自己占一行就是完整的。
          这段中文是正文，不是注脚：12px 的汉字低于这套界面自己的下限；命令是拉丁，可以小一号。
        */}
        <div id="agent-header" className="text-muted-foreground space-y-1 text-sm">
          <p>第一行可以写格子头，和 Agent 写的一样：</p>
          <code className="block font-mono text-xs">{HEADER}</code>
        </div>
      </div>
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
