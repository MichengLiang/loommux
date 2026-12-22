/*
 * 写一格：这台 kernel 的又一个键盘，一直在最下面。运行是对象的 submit，看一眼是 look，不经门里的等待：结果本来就在这一页上长
 * 出来。能不能交由守卫说，页面不另判；为什么不能，写在按钮左边留好的位置上（docs/explanation/pages.rst 的“界面上的名字”）。
 */
import type { CommandView } from '@hypermorph/view'
import { type KeyboardEvent, useCallback, useEffect, useId, useState } from 'react'

import { CodeInput } from '@/components/live/code-input'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'

import { takeCreated } from './place'
import { commandOf, type Kernel } from './use-kernel'

const PYTHON = { name: 'python' }
const ignore = () => {}

const RESTART = '先在“更多”里重启'

/**
 * 守卫说此刻不能按的一条命令，对人怎样说：守卫的后半句是 Agent 手里的工具名，页面上没有，这几种换成页面上的下一步；别的照守卫的
 * 原话。看一眼不因为正忙被拒，它在忙时被拒是上一眼还没看完，所以忙着的那一句只给运行。
 */
function toldTo(status: Kernel['status'], command: CommandView | undefined): string | null {
  const reason = command?.unavailable ?? null
  if (reason === null) return null
  if (status === 'dead' || status === 'failed') return RESTART
  return status === 'busy' && command?.name === 'submit' ? '跑完这一格才能运行下一格' : reason
}

/** 草稿按 kernel 各留一份，活在这个标签页里：刷新、去别处再回来都在，关掉标签页就清掉。 */
function useDraft(id: string) {
  const key = `loommux:draft:${id}`
  const [draft, setDraft] = useState(() => {
    try {
      return sessionStorage.getItem(key) ?? ''
    } catch {
      return ''
    }
  })
  useEffect(() => {
    try {
      sessionStorage.setItem(key, draft)
    } catch {
      // 隐私模式下会抛；草稿活在这一屏里也够用。
    }
  }, [key, draft])
  return [draft, setDraft] as const
}

function useCompose({ id, live, status }: Kernel, onSent: (kind: 'submit' | 'look') => void) {
  const [draft, setDraft] = useDraft(id)
  /** 没有交成的话；reason 是守卫那时的原话，它变了，这句话就过时了。 */
  const [refused, setRefused] = useState<{
    words: string
    by: CommandView
    reason: string | null
  }>()
  const [sending, setSending] = useState(false)
  const submit = commandOf(live, 'submit')
  const look = commandOf(live, 'look')
  const send = async (command: CommandView | undefined) => {
    if (command === undefined || sending || draft.trim() === '') return
    const refuse = (words: string, reason: string | null = null) =>
      setRefused({ words, by: command, reason })
    const told = toldTo(status, command)
    if (told !== null) return refuse(told, command.unavailable)
    // 交出去的一格在列表里找得到，当场清空：回答还在路上时接着打的是下一格。看一眼常要接着再看，字留着。
    const running = command === submit
    if (running) setDraft('')
    setSending(true)
    const outcome = await live.invoke(command, { source: draft })
    setSending(false)
    if (!outcome.ok) {
      if (running) setDraft((since) => (since === '' ? draft : `${draft}\n${since}`))
      return refuse(outcome.message)
    }
    setRefused(undefined)
    onSent(running ? 'submit' : 'look')
  }
  const edit = (text: string) => {
    // 没交成时把字还回编辑器，它也回报一次：那不是人在改，说为什么的那句话要留着。
    if (text === draft) return
    setDraft(text)
    setRefused(undefined)
  }
  const now = refused && commandOf(live, refused.by.name)?.unavailable
  const stale = refused?.reason != null && refused.reason !== now
  const refusal = refused === undefined || stale ? null : refused.words
  return { draft, edit, refusal, reason: toldTo(status, submit), sending, submit, look, send }
}

/** 按钮左边那一行：刚才为什么没交成，此刻为什么不能运行，都没有时写怎样运行。它一直占着这一行，字换了别的不动。 */
function Said({ refusal, reason }: { refusal: string | null; reason: string | null }) {
  const words = refusal ?? reason ?? 'Ctrl + Enter 运行'
  return (
    <output
      title={words}
      className={`min-w-0 flex-1 truncate text-sm ${refusal === null ? 'text-muted-foreground' : 'text-destructive-foreground'}`}
    >
      {words}
    </output>
  )
}

/** 编辑器只把 Ctrl 加 Enter 交给表单；笔记本里 Shift 加 Enter 也是运行，在它换行之前截下。 */
function runOnShiftEnter(event: KeyboardEvent<HTMLFormElement>) {
  if (event.key !== 'Enter' || !event.shiftKey || event.nativeEvent.isComposing) return
  event.preventDefault()
  event.stopPropagation()
  event.currentTarget.requestSubmit()
}

/** 按不了的用 aria-disabled：按下去说得出为什么，焦点也不会因为它忽然没了。 */
const off = (command: CommandView | undefined, sending: boolean) =>
  sending || command?.available === false || undefined

export function Compose({
  kernel,
  onSent,
}: {
  kernel: Kernel
  onSent: (kind: 'submit' | 'look') => void
}) {
  const { id } = kernel
  const field = useId()
  const label = useId()
  const { draft, edit, refusal, reason, sending, submit, look, send } = useCompose(kernel, onSent)
  // 编辑区画出来才接得住焦点：新建以后走进来时，这台可能还没有连上。
  const enter = useCallback(
    (editor: HTMLElement | null) => {
      if (editor !== null && takeCreated(id)) editor.focus()
    },
    [id],
  )
  const shape = submit?.parameters[0]?.shape
  if (shape === undefined) return null
  return (
    <form
      aria-label="写一格"
      className="shrink-0 space-y-2 [&_.cm-content]:min-h-9! [&_.cm-editor]:max-h-[30svh]!"
      onKeyDownCapture={runOnShiftEnter}
      onSubmit={(event) => {
        event.preventDefault()
        void send(submit)
      }}
    >
      <Label id={label} htmlFor={field} className="sr-only">
        代码
      </Label>
      <CodeInput
        id={field}
        shape={{ ...shape, examples: ['写一格…'] }}
        value={draft}
        onChange={(value) => edit(typeof value === 'string' ? value : '')}
        onBlur={ignore}
        inputRef={enter}
        required={false}
        error={null}
        described={{ 'aria-labelledby': label }}
        mark={PYTHON}
      />
      <div className="flex items-center gap-2">
        <Said refusal={refusal} reason={reason} />
        <Button
          type="button"
          variant="outline"
          size="sm"
          title={look?.unavailable ?? '不进历史，kernel 忙着也能看'}
          aria-disabled={off(look, sending)}
          onClick={() => void send(look)}
        >
          看一眼
        </Button>
        <Button type="submit" size="sm" aria-disabled={off(submit, sending)}>
          运行
        </Button>
      </div>
    </form>
  )
}
