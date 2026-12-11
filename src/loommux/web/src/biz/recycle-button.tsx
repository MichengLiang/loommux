/*
 * kernel 卡片上的回收（docs/explanation/recycling.rst 的“最后操作与回收”）。人照卡片上写着的最后操作做判断，打开确认的那一刻
 * 就把它定下来，作为 seen 带上：确认开着时有人用过这个 kernel，卡片上的数跟着变，按下时再取就护不住什么了。
 *
 * 不用 SDK 的通用命令控件：它把 recycle 的每个参数画成表单项，seen 就成了一个要人自己抄时间戳的输入框，而这个数页面本来
 * 就有。不可用的原因（守卫的原话）照通用控件的做法：按钮带 aria-disabled，悬停与读屏都读得到那句话。
 */
import { useId, useState } from 'react'

import { commandLabel } from '@/components/live/command-control'
import type { Live } from '@/components/live/use-live'
import { useBaseUrl, useCaller } from '@/components/live/watching'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'

import { moment } from './ago'
import { recycleSeen } from './recycle'
import { fieldOf } from './view'

const ENDED = '这个 kernel 已经不在了'

/** 字段上的一段文字；还没到或不是文字时为 null。 */
const textOf = (value: unknown): string | null => (typeof value === 'string' ? value : null)

/** 此刻能不能按、为什么不能（守卫的原话，或对象已经结束），以及卡片此刻显示的最后操作与描述。 */
function availability(live: Live) {
  const command = live.view?.commands.find((candidate) => candidate.name === 'recycle')
  const touched = textOf(fieldOf(live.view, 'touched')?.value)
  const reason = live.status === 'closed' ? ENDED : (command?.unavailable ?? null)
  return {
    command,
    reason,
    touched,
    description: textOf(fieldOf(live.view, 'description')?.value),
    available: command !== undefined && command.available && reason === null && touched !== null,
  }
}

/** 确认：回收谁（号与它在做什么）、带着看到的哪一刻、连同哪些子 kernel。 */
function Confirm({
  id,
  description,
  seen,
  descendants,
  onRecycle,
}: {
  id: string
  description: string | null
  seen: string | null
  descendants: readonly string[]
  onRecycle: () => void
}) {
  return (
    <AlertDialogContent>
      <AlertDialogHeader>
        <AlertDialogTitle>
          回收 <span className="font-mono">{id}</span>
          {description === null ? null : <span className="wrap-anywhere">（{description}）</span>}
          ？这件事撤不回来
        </AlertDialogTitle>
        {/* 说明只有一段：aria-describedby 只指向一个 Description，两段时后挂上的那段顶掉前一段（recycle-bar.tsx 同）。 */}
        <AlertDialogDescription render={<div />} className="space-y-2 wrap-anywhere">
          {seen === null ? null : (
            <p>带着你看到的最后操作（{moment(seen)}）：那以后有人用过它，就不收。</p>
          )}
          {descendants.length === 0 ? null : (
            <p>
              连同 {descendants.length} 个子 kernel：
              <span className="font-mono">{descendants.join('、')}</span>
            </p>
          )}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancel>再想想</AlertDialogCancel>
        <AlertDialogAction variant="destructive" onClick={onRecycle}>
          回收
        </AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  )
}

/** descendants：这一组里随它回收的子 kernel（docs/explanation/recycling.rst 的“一组 kernel”）。 */
export function RecycleButton({
  live,
  id,
  descendants,
}: {
  live: Live
  id: string
  descendants: readonly string[]
}) {
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const reasonId = useId()
  const [open, setOpen] = useState(false)
  const [seen, setSeen] = useState<string | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const { command, reason, touched, description, available } = availability(live)
  if (command === undefined) return null
  const label = commandLabel(command)
  const recycle = () => {
    setOpen(false)
    if (seen !== null) void recycleSeen(id, seen, { caller, baseUrl }).then(setFailure)
  }
  return (
    <div className="flex flex-col gap-1" data-command="recycle">
      <AlertDialog
        open={open}
        onOpenChange={(next) => {
          if (next && !available) return
          if (next) {
            setSeen(touched)
            setFailure(null)
          }
          setOpen(next)
        }}
      >
        <AlertDialogTrigger
          render={
            <Button
              size="sm"
              variant="destructive"
              className="aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
              title={reason ?? label}
              {...(available ? {} : { 'aria-disabled': true })}
              {...(reason === null ? {} : { 'aria-describedby': reasonId })}
            />
          }
        >
          {label}
        </AlertDialogTrigger>
        <Confirm
          id={id}
          description={description}
          seen={seen}
          descendants={descendants}
          onRecycle={recycle}
        />
      </AlertDialog>
      {reason === null ? null : (
        <span id={reasonId} className="sr-only">
          {reason}
        </span>
      )}
      {failure === null ? null : (
        <p role="alert" className="max-w-56 text-sm text-destructive">
          {failure}
        </p>
      )}
    </div>
  )
}
