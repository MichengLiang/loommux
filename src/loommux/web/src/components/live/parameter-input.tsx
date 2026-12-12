import { markOf, type ParameterView, type Shape } from '@hypermorph/view'
import { type ReactNode, useEffect, useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input as TextBox } from '@/components/ui/input'
import { InputGroup, InputGroupAddon, InputGroupInput, InputGroupText } from '@/components/ui/input-group'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Switch } from '@/components/ui/switch'
import { Textarea } from '@/components/ui/textarea'
import { CodeInput } from './code-input'
import { FileInput } from './file-field'
import { Input, type InputProps } from './matching'
import { choiceWords } from './shape-value'
import { UnparsedJson } from './validation'

/*
 * 默认的填：参数那一格（名字、输入控件、解释、报错）与每个形状词的输入控件，后者登记在 defaultMatching.inputs（matching.tsx）。
 *
 * 填的件用的是与看同一份声明（docs/explanation/matching/defaults.rst 的“填的默认”）：标题是输入框的名字，没说就是参数名，
 * 不从解释里裁一个出来；解释写在输入框下面；例子是占位的字；单位是输入框的后缀；每个取值的标题写在选项上、解释写在
 * 选项旁，提交的仍是原来的取值；可以分行的文字用多行输入框，标了文法的文字用代码编辑器（code-input.tsx）。
 *
 * 标签带 id（<id>-label），described 里的 aria-labelledby 指向它：不是原生输入框的件（contenteditable 的编辑区）照它得到
 * 名字，并把 id 放在自己能聚焦的元素上；点标签时聚焦那个元素，<label for> 对它不起作用。
 *
 * 约束仍写成原生输入属性（数字框的上下界与步长、文字框的长度），检查与报错由表单的钩子给出，权威结论仍在 Runtime。
 * 报错写在输入框下面预留的那一行，输入框经 aria-describedby 指向它。空的文字框是没给，不是空串：没有默认值的参数
 * 没给就是“必须填写”，提交时才说，名字旁的星号事先说出要填。一列文字（例如一个端点上可用的模型）画成多行输入框，每行一项。一份 Content 是文件选择框，
 * 选中即上传，交回的 Content 是参数的值。
 *
 * 结构的值按形状组合（defaults.rst 的“结构的值”）：记录填成一组字段，成员不是文字的一列填成逐项的一列，两者里面的
 * 每一处都经 Input 按它的形状填；映射、元组与说不出形状的值用代码编辑器按 JSON 填。交出去的值的类型与形状一致。
 */

export function ParameterInput({
  parameter,
  value,
  onChange,
  onBlur,
  inputRef,
  error,
}: {
  parameter: ParameterView
  value: unknown
  onChange: (value: unknown) => void
  onBlur: () => void
  inputRef: (element: HTMLElement | null) => void
  error: string | null
}) {
  const id = `parameter-${parameter.name}`
  const explanation = parameter.description
  // 输入框先指向解释、再指向报错：读屏器念完名字接着念它是什么意思，填错时再念哪里不对。
  const describedBy = [explanation ? `${id}-description` : null, error === null ? null : `${id}-error`].filter(Boolean).join(' ')
  const described = {
    ...(error === null ? {} : { 'aria-invalid': true as const }),
    ...(describedBy ? { 'aria-describedby': describedBy } : {}),
    'aria-labelledby': `${id}-label`,
  }
  return (
    <div className="grid gap-1.5">
      <Label id={`${id}-label`} htmlFor={id} onClick={() => document.getElementById(id)?.focus()}>
        {parameter.title ?? parameter.name}
        {/* 事先说出要填；读屏由输入框的 required 说出“必填”，星号不念。开关画出来是关着的，已经给了值。 */}
        {parameter.required && parameter.shape.kind !== 'toggle' && (
          <span aria-hidden="true" className="-ml-1 text-destructive">
            *
          </span>
        )}
      </Label>
      <Input
        id={id}
        shape={parameter.shape}
        value={value}
        onChange={onChange}
        onBlur={onBlur}
        inputRef={inputRef}
        required={parameter.required}
        error={error}
        described={described}
      />
      {explanation && (
        <p id={`${id}-description`} className="text-sm text-muted-foreground">
          {explanation}
        </p>
      )}
      {/*
        报错落在预留的这一行：说出来时不挪动别的东西。离开输入框的检查在按下提交的那一下说话，这一行若是新长出来的，
        会把提交按钮推开，这一下就落空（ui-projection.rst 的“表单”一节）。
      */}
      <p id={`${id}-error`} className="min-h-5 text-sm text-destructive">
        {error}
      </p>
    </div>
  )
}

type Of<K extends Shape['kind']> = InputProps & { shape: Shape & { kind: K } }

/** 例子的第一个作占位的字；一列值的例子每项一行，与输入框的写法相同。 */
export function placeholderOf(shape: Shape): string | undefined {
  const example = shape.examples?.[0]
  if (example === undefined || example === null) return undefined
  return Array.isArray(example) ? example.join('\n') : typeof example === 'object' ? JSON.stringify(example) : String(example)
}

/** 可空的参数照取值那一种画：空着就是不给。 */
export function OptionalInput(props: Of<'optional'>) {
  return <Input {...props} shape={props.shape.inner} />
}

export function ToggleInput({ id, value, onChange, onBlur, inputRef, described }: InputProps) {
  return <Switch id={id} ref={inputRef} checked={Boolean(value)} onCheckedChange={onChange} onBlur={onBlur} {...described} />
}

export function ChoiceInput({ id, shape, value, onChange, onBlur, inputRef, described }: Of<'choice'>) {
  // items 让选择框关着时也写所选取值的标题；没有它，SelectValue 写的是原值。
  const items = shape.values.map((option) => ({ value: String(option), label: choiceWords(shape, option).title ?? String(option) }))
  return (
    <Select items={items} value={value === undefined ? undefined : String(value)} onValueChange={onChange}>
      {/* 与别的输入框一样占满整行：下拉随它变宽，选项旁的解释才放得下。 */}
      <SelectTrigger id={id} ref={inputRef} onBlur={onBlur} className="w-full" {...described}>
        <SelectValue placeholder="请选择" />
      </SelectTrigger>
      <SelectContent>
        {shape.values.map((option) => {
          const { title, explanation } = choiceWords(shape, option)
          return (
            <SelectItem key={String(option)} value={String(option)}>
              <span>{title ?? String(option)}</span>
              {explanation !== undefined && <span className="text-muted-foreground">{explanation}</span>}
            </SelectItem>
          )
        })}
      </SelectContent>
    </Select>
  )
}

/**
 * 数字框；声明了单位时单位是框里的后缀（input-group），与数连读。焦点描边画在整个组上，由壳的焦点规则管
 * （showhouse 的 index.css）。
 */
export function NumberInput({ id, shape, value, onChange, onBlur, inputRef, required, described }: Of<'range' | 'number'>) {
  const unit = markOf(shape, 'Unit')?.unit
  const box = {
    id,
    ref: inputRef,
    type: 'number',
    required,
    min: shape.minimum,
    max: shape.maximum,
    step: shape.integer ? 1 : 'any',
    placeholder: placeholderOf(shape),
    value: value === undefined ? '' : String(value),
    onChange: (event: { target: { value: string } }) => onChange(event.target.value === '' ? undefined : Number(event.target.value)),
    onBlur,
    ...described,
  }
  if (typeof unit !== 'string') return <TextBox {...box} />
  return (
    <InputGroup>
      <InputGroupInput {...box} />
      <InputGroupAddon align="inline-end">
        <InputGroupText>{unit}</InputGroupText>
      </InputGroupAddon>
    </InputGroup>
  )
}

/** 一列文字每行一项；成员是别的形状时逐项填。 */
export function CollectionInput(props: Of<'collection'>) {
  if (props.shape.items.kind !== 'text') return <ItemsInput {...props} />
  const { id, shape, required, value, onChange, onBlur, inputRef, described } = props
  return (
    <LinesInput
      id={id}
      required={required}
      placeholder={placeholderOf(shape) ?? '每行一项'}
      value={value}
      onChange={onChange}
      onBlur={onBlur}
      inputRef={inputRef}
      described={described}
    />
  )
}

export function FileInputEntry({ id, value, onChange, onBlur, inputRef, described }: InputProps) {
  return <FileInput id={id} value={value} onChange={onChange} onBlur={onBlur} inputRef={inputRef} described={described} />
}

/** 报错那一行的 id：参数那一格交下来的 aria-describedby 里以 -error 结尾的那一个。里面的每一处输入框都指向它。 */
function errorIdOf(described: InputProps['described']): string | undefined {
  return described['aria-describedby']?.split(' ').find((token) => token.endsWith('-error'))
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value) && !(value instanceof UnparsedJson)
}

/**
 * 结构里面的一处：名字（字段的标题或“第 N 项”）、经 Input 填的那个值与它的解释。报错不在这里说：它写在参数那一格
 * 预留的一行里，句子说出是哪一处（validation.ts 的 violationText）；输入框照样经 aria-describedby 指向那一行。
 */
function Part({
  id,
  label,
  shape,
  required,
  star,
  value,
  onChange,
  onBlur,
  inputRef,
  error,
  errorId,
  children,
}: {
  id: string
  label: string
  shape: Shape
  required: boolean
  /** 名字旁写不写星号：记录里必填的字段写，一列里的每一项不写（项本来就在，星号只是噪声）。 */
  star: boolean
  value: unknown
  onChange: (value: unknown) => void
  onBlur: () => void
  inputRef: (element: HTMLElement | null) => void
  error: string | null
  errorId: string | undefined
  children?: ReactNode
}) {
  const explanation = shape.description
  const describedBy = [explanation ? `${id}-description` : null, error === null ? null : errorId].filter(Boolean).join(' ')
  const described = {
    ...(describedBy ? { 'aria-describedby': describedBy } : {}),
    'aria-labelledby': `${id}-label`,
  }
  return (
    <div className="grid min-w-0 gap-1.5" data-part={id}>
      <div className="flex min-w-0 items-center justify-between gap-2">
        <Label id={`${id}-label`} htmlFor={id} onClick={() => document.getElementById(id)?.focus()}>
          {label}
          {star && shape.kind !== 'toggle' && (
            <span aria-hidden="true" className="-ml-1 text-destructive">
              *
            </span>
          )}
        </Label>
        {children}
      </div>
      <Input id={id} shape={shape} value={value} onChange={onChange} onBlur={onBlur} inputRef={inputRef} required={required} error={error} described={described} />
      {explanation && (
        <p id={`${id}-description`} className="text-sm text-muted-foreground">
          {explanation}
        </p>
      )}
    </div>
  )
}

// 表单的钩子拿 inputRef 聚焦报错的那一项：交给结构里的第一处，其余的不登记。
const ignore = () => {}

/**
 * 记录填成一组字段：每个字段经 Input 按它的形状填，标题、解释与星号照单个参数的规矩。可以不给的字段空着就是不给，
 * 交出的对象里没有它，Python 取它的默认值；一个字段都没填时交出空的一组，必填的字段由检查说“缺少”。
 */
export function RecordInput({ id, shape, value, onChange, onBlur, inputRef, error, described }: Of<'record'>) {
  const current = isRecord(value) ? value : {}
  const errorId = errorIdOf(described)
  const set = (name: string, next: unknown) => {
    const rest = Object.fromEntries(Object.entries(current).filter(([key]) => key !== name))
    onChange(next === undefined ? rest : { ...rest, [name]: next })
  }
  return (
    <div role="group" aria-labelledby={described['aria-labelledby']} className="grid min-w-0 gap-3 rounded-md border p-3" data-record={id}>
      {shape.fields.map((field, index) => (
        <Part
          key={field.name}
          id={`${id}-${field.name}`}
          label={field.shape.title ?? field.name}
          shape={field.shape}
          required={field.required}
          star={field.required}
          value={current[field.name]}
          onChange={(next) => set(field.name, next)}
          onBlur={onBlur}
          inputRef={index === 0 ? inputRef : ignore}
          error={error}
          errorId={errorId}
        />
      ))}
    </div>
  )
}

/**
 * 成员不是文字的一列逐项填：每一项经 Input 按成员的形状填，可以加一项、删掉一项；一项都没有是没给。新的一项是记录时
 * 从空的一组起（字段的默认值在 Python 那边），别的形状从空着起。每一项有自己的键：删掉中间的一项时，后面那几项里
 * 自己留着原文的输入框（多行文字、代码编辑器）跟着它们自己的值走，不错位。
 */
function ItemsInput({ id, shape, value, onChange, onBlur, inputRef, error, described }: Of<'collection'>) {
  const items = Array.isArray(value) ? value : []
  const next = useRef(0)
  const fresh = (count: number) => Array.from({ length: count }, () => next.current++)
  const [keys, setKeys] = useState(() => fresh(items.length))
  // 外面换了值（表单重置、提交以后清空）而项数对不上时，键重新发一遍。
  useEffect(() => {
    if (keys.length !== items.length) setKeys(fresh(items.length))
  }, [items.length, keys.length])
  const errorId = errorIdOf(described)
  const emit = (list: unknown[], order: number[]) => {
    setKeys(order)
    onChange(list.length === 0 ? undefined : list)
  }
  const add = () => emit([...items, shape.items.kind === 'record' ? {} : undefined], [...keys, ...fresh(1)])
  const remove = (index: number) => emit(items.toSpliced(index, 1), keys.toSpliced(index, 1))
  const change = (index: number, item: unknown) => onChange(items.with(index, item))
  return (
    <div role="group" aria-labelledby={described['aria-labelledby']} className="grid min-w-0 gap-3" data-items={id}>
      {items.map((item, index) => {
        const key = keys[index] ?? index
        return (
          <Part
            key={key}
            id={`${id}-${key}`}
            label={`第 ${index + 1} 项`}
            shape={shape.items}
            required
            star={false}
            value={item}
            onChange={(changed) => change(index, changed)}
            onBlur={onBlur}
            inputRef={index === 0 ? inputRef : ignore}
            error={error}
            errorId={errorId}
          >
            <Button type="button" variant="ghost" size="sm" aria-label={`删掉第 ${index + 1} 项`} onClick={() => remove(index)}>
              删掉
            </Button>
          </Part>
        )
      })}
      <div>
        <Button type="button" variant="outline" size="sm" onClick={add} data-add={id}>
          加一项
        </Button>
      </div>
    </div>
  )
}

function jsonText(value: unknown): string {
  if (value === undefined || value === null) return ''
  if (value instanceof UnparsedJson) return value.text
  return JSON.stringify(value, null, 2)
}

/**
 * 映射、元组与说不出形状的值没有专门的件：用代码编辑器按 JSON 填，交出解析后的值。写得不是 JSON 时交出
 * UnparsedJson，检查说出来，表单不交；空着是没给。编辑器自己留着原文：外面换了值（重置）才换进去。
 */
export function JsonInput(props: InputProps) {
  const { value, onChange } = props
  const [text, setText] = useState(() => jsonText(value))
  const sent = useRef(value)
  useEffect(() => {
    if (value === sent.current) return
    sent.current = value
    setText(jsonText(value))
  }, [value])
  const change = (typed: unknown) => {
    const written = typeof typed === 'string' ? typed : ''
    setText(written)
    let parsed: unknown
    if (written.trim() === '') parsed = undefined
    else {
      try {
        parsed = JSON.parse(written)
      } catch (failure) {
        parsed = new UnparsedJson(written, failure instanceof Error ? failure.message : String(failure))
      }
    }
    sent.current = parsed
    onChange(parsed)
  }
  return <CodeInput {...props} value={text} onChange={change} mark={{ name: 'json' }} />
}

/**
 * 文字，以及没有专门输入控件的形状：多行文字（Multiline）画成多行输入框，回车是换行，提交用按钮。标了文法的文字
 * 由表里的 Language 一项（代码编辑器）填，不到这里。
 */
export function TextInput({ id, shape, value, onChange, onBlur, inputRef, required, described }: InputProps) {
  const limits = shape.kind === 'text' ? shape : null
  const placeholder = placeholderOf(shape)
  const text = (event: { target: { value: string } }) => onChange(event.target.value === '' ? undefined : event.target.value)
  return limits?.format === 'multiline' ? (
    <Textarea
      id={id}
      ref={inputRef}
      required={required}
      minLength={limits.minLength}
      maxLength={limits.maxLength}
      rows={6}
      placeholder={placeholder}
      value={value === undefined ? '' : String(value)}
      onChange={text}
      onBlur={onBlur}
      {...described}
    />
  ) : (
    <TextBox
      id={id}
      ref={inputRef}
      required={required}
      minLength={limits?.minLength}
      maxLength={limits?.maxLength}
      placeholder={placeholder}
      value={value === undefined ? '' : String(value)}
      onChange={text}
      onBlur={onBlur}
      {...described}
    />
  )
}

/**
 * 每行一项，空行与行首行尾的空白不算。输入框自己留着原文、交出去的是列表：按列表回填原文，
 * 刚敲下的换行会被当成空行吞掉，下一项就写不进去。一项都没有是没给。
 */
function LinesInput({
  id,
  required,
  placeholder,
  value,
  onChange,
  onBlur,
  inputRef,
  described,
}: {
  id: string
  required: boolean
  placeholder: string
  value: unknown
  onChange: (value: unknown) => void
  onBlur: () => void
  inputRef: (element: HTMLElement | null) => void
  described: object
}) {
  const [text, setText] = useState(() => (Array.isArray(value) ? value.join('\n') : ''))
  return (
    <Textarea
      id={id}
      ref={inputRef}
      required={required}
      rows={4}
      placeholder={placeholder}
      value={text}
      onBlur={onBlur}
      {...described}
      onChange={(event) => {
        setText(event.target.value)
        const lines = event.target.value
          .split('\n')
          .map((line) => line.trim())
          .filter(Boolean)
        onChange(lines.length === 0 ? undefined : lines)
      }}
    />
  )
}
