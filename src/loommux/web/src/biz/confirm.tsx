import { useState, type ComponentProps, type ReactNode } from 'react'

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'

/** 确认一件撤不回来的事：等它有了结果才关，没成时为什么写在这里，再按一次就是再试。 */
export function Confirm({
  title,
  action,
  acting,
  open,
  onClose,
  onConfirm,
  children,
  ...content
}: {
  title: string
  /** 按钮上的字，与等结果时换成的字。 */
  action: string
  acting: string
  open: boolean
  onClose: () => void
  /** 成了交回 null，没成交回为什么。 */
  onConfirm: () => Promise<string | null>
  children: ReactNode
} & Pick<ComponentProps<typeof AlertDialogContent>, 'className' | 'finalFocus'>) {
  const [failure, setFailure] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const close = () => {
    setFailure(null)
    onClose()
  }
  const confirm = async () => {
    setBusy(true)
    const said = await onConfirm()
    setBusy(false)
    if (said === null) close()
    else setFailure(said)
  }
  return (
    <AlertDialog open={open} onOpenChange={(next) => !next && !busy && close()}>
      <AlertDialogContent {...content}>
        {/* 缺省的一列照最长的一行撑宽，长的名字截不短。 */}
        <AlertDialogHeader className="grid-cols-[minmax(0,1fr)]">
          <AlertDialogTitle>{title}</AlertDialogTitle>
          {/* 说明只有一段：对话框的 aria-describedby 只指向一个，写成两段时读屏只念后一段。 */}
          <AlertDialogDescription render={<div />} className="w-full space-y-2 wrap-anywhere">
            {children}
          </AlertDialogDescription>
          {failure !== null && (
            <p role="alert" className="text-destructive-foreground text-sm">
              {failure}
            </p>
          )}
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel aria-disabled={busy || undefined}>取消</AlertDialogCancel>
          {/* 不用 disabled：按下去的那一刻它就失去焦点，没成以后键盘要从页面开头走回来。 */}
          <Button
            variant="destructive"
            className="min-w-24 tabular-nums"
            aria-disabled={busy || undefined}
            aria-busy={busy || undefined}
            onClick={() => !busy && void confirm()}
          >
            {busy ? acting : action}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
