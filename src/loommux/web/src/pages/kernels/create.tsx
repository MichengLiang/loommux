/* 新建一台。值合不合格、为什么不收，由表单的钩子照守护者的声明说（@/components/live/use-command-form）。 */
import type { CommandView } from '@hypermorph/view'
import { Plus } from 'lucide-react'
import { type ReactNode, useId, useState } from 'react'
import { Controller } from 'react-hook-form'

import type { BoardRows } from '@/biz/board'
import { byGroup } from '@/biz/group'
import { useCommandForm } from '@/components/live/use-command-form'
import { type Live, useLive } from '@/components/live/use-live'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'

import { enterCreated } from './$id/place'

type CommandForm = ReturnType<typeof useCommandForm>

/** 一项：名字、控件与下面一行。平常写说明，填错时换成错在哪里，位置不变。 */
function Field({
  id,
  label,
  hint,
  error,
  children,
}: {
  id: string
  label: string
  hint: string
  error?: string
  children: ReactNode
}) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      <p
        id={`${id}-said`}
        role={error ? 'alert' : undefined}
        className={`min-h-5 text-sm ${error ? 'text-destructive-foreground' : 'text-muted-foreground'}`}
      >
        {error ?? hint}
      </p>
    </div>
  )
}

function TextField({
  form: { form, errors },
  name,
  placeholder,
  ...words
}: {
  form: CommandForm
  name: string
  label: string
  hint: string
  placeholder: string
}) {
  const id = useId()
  // 这几栏的写法只挡空白与换行，单行框里打不出换行；照声明说，写出来是一段正则。
  const written: unknown = form.watch(name)
  const blank = typeof written !== 'string' || written.trim() === ''
  const error = errors[name] && (blank ? '必须填写' : errors[name])
  return (
    <Field id={id} error={error} {...words}>
      <Controller
        name={name}
        control={form.control}
        render={({ field }) => (
          <Input
            id={id}
            ref={field.ref}
            value={typeof field.value === 'string' ? field.value : ''}
            // 空着是没有给，不是空的一句。
            onChange={(event) => field.onChange(event.target.value || undefined)}
            onBlur={field.onBlur}
            placeholder={placeholder}
            aria-invalid={error ? true : undefined}
            aria-describedby={`${id}-said`}
          />
        )}
      />
    </Field>
  )
}

function ParentField({ form: { form, errors }, rows }: { form: CommandForm; rows?: BoardRows }) {
  const id = useId()
  const items = [
    { value: null, label: '不放进哪一组' },
    ...[...(rows ?? [])]
      .sort(([left], [right]) => byGroup(left, right))
      .map(([value, row]) => ({ value, label: `${value} ${row.description}` })),
  ]
  return (
    <Field id={id} label="放进哪一组" hint="那一台回收时，它随之回收" error={errors.parent}>
      <Controller
        name="parent"
        control={form.control}
        render={({ field }) => (
          <Select
            items={items}
            value={(field.value as string | undefined) ?? null}
            onValueChange={(next) => field.onChange(next ?? undefined)}
          >
            <SelectTrigger id={id} className="w-full min-w-0" aria-describedby={`${id}-said`}>
              <SelectValue className="truncate" />
            </SelectTrigger>
            <SelectContent>
              {items.map(({ value, label }) => (
                <SelectItem key={value ?? ''} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        )}
      />
    </Field>
  )
}

function Form({ live, command, rows }: { live: Live; command: CommandView; rows?: BoardRows }) {
  const form = useCommandForm(live, command)
  const { isSubmitting } = form.form.formState
  return (
    <form
      noValidate
      className="grid gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        // 新建是为了用它：直接到它那一页，那里写着启动到哪一步了。
        void form.submit().then((outcome) => {
          if (outcome.ok) enterCreated(String(outcome.value))
        })
      }}
    >
      <TextField
        form={form}
        name="description"
        label="描述"
        hint="一行，说它在做什么；列表里靠它认出这一台"
        placeholder="跑登录模块的测试"
      />
      <TextField
        form={form}
        name="cwd"
        label="工作目录"
        hint="已经有的目录，~ 是家目录；空着就用守护者的"
        placeholder="/home/…"
      />
      <ParentField form={form} rows={rows} />
      {form.failure !== null && (
        <p role="alert" className="text-destructive-foreground text-sm">
          {form.failure}
        </p>
      )}
      <DialogFooter>
        <DialogClose render={<Button type="button" variant="outline" />}>取消</DialogClose>
        <Button type="submit" disabled={isSubmitting}>
          新建
        </Button>
      </DialogFooter>
    </form>
  )
}

export function Create({ rows }: { rows?: BoardRows }) {
  const live = useLive('daemon')
  const command = live.view?.commands.find(({ name }) => name === 'create')
  const [open, setOpen] = useState(false)
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger render={<Button size="sm" disabled={command === undefined} />}>
        <Plus data-icon="inline-start" />
        新建
      </DialogTrigger>
      <DialogContent showCloseButton={false} className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>新建 Kernel</DialogTitle>
        </DialogHeader>
        {command !== undefined && <Form live={live} command={command} rows={rows} />}
      </DialogContent>
    </Dialog>
  )
}
