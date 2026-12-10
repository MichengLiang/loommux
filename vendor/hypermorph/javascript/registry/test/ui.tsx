import type { ReactElement, ReactNode } from 'react'

/*
 * shadcn 原子的替身：渲染组件引 @/components/ui/*，那是应用里装的原子，测试里没有（tsconfig.json 的 paths 指到这里）。
 * 每个替身只画一个带名字的元素和它的孩子，测试据此看出画的是哪一个件，不关心原子的样子。
 */

type Props = { children?: ReactNode; [key: string]: unknown }

function stub(name: string) {
  return function Stub({ children }: Props) {
    return <span data-ui={name}>{children}</span>
  }
}

/**
 * 输入类原子的替身另外写出几项属性（data-占位字、data-aria-describedby……）：填的件要交给原子的正是这些——
 * 例子作占位、单位作后缀、解释由 aria-describedby 指过去、选项的标题经 items 交给选择框。
 */
function field(name: string, keep: string[]) {
  return function Stub({ children, ...props }: Props) {
    const kept = Object.fromEntries(
      keep.filter((key) => props[key] !== undefined).map((key) => [`data-${key}`, typeof props[key] === 'string' ? props[key] : JSON.stringify(props[key])]),
    )
    return (
      <span data-ui={name} {...kept}>
        {children}
      </span>
    )
  }
}

const INPUT_PROPS = ['type', 'placeholder', 'min', 'max', 'aria-describedby', 'aria-invalid', 'aria-labelledby']

export const Progress = stub('progress')
export const Card = stub('card')
export const CardContent = stub('card-content')
export const CardDescription = stub('card-description')
export const CardFooter = stub('card-footer')
export const CardHeader = stub('card-header')
export const CardTitle = stub('card-title')
export const Input = field('input', INPUT_PROPS)
export const InputGroup = stub('input-group')
export const InputGroupInput = field('input-group-input', INPUT_PROPS)
export const InputGroupAddon = field('input-group-addon', ['align'])
export const InputGroupText = stub('input-group-text')
export const Label = stub('label')
export const Textarea = field('textarea', INPUT_PROPS)
export const Switch = stub('switch')
export const Button = stub('button')
export const Select = field('select', ['items'])
export const SelectContent = stub('select-content')
export const SelectItem = stub('select-item')
export const SelectTrigger = stub('select-trigger')
export const SelectValue = stub('select-value')
export const ToggleGroup = stub('toggle-group')
// 分段选项的状态语言在类名上（当前值托起、悬停按下），替身写出它。
export const ToggleGroupItem = field('toggle-group-item', ['className'])
export const Tooltip = stub('tooltip')
export const TooltipContent = stub('tooltip-content')
/** 触发元素经 render 交来时（浮层包着一个控件），替身画出 render 里的孩子：测试要看得到被包着的那个控件。 */
export function TooltipTrigger({ children, render }: { children?: ReactNode; render?: ReactElement<{ children?: ReactNode }> }) {
  return <span data-ui="tooltip-trigger">{children ?? render?.props.children}</span>
}
export const Dialog = stub('dialog')
export const DialogClose = stub('dialog-close')
export const DialogContent = stub('dialog-content')
export const DialogDescription = stub('dialog-description')
export const DialogFooter = stub('dialog-footer')
export const DialogHeader = stub('dialog-header')
export const DialogTitle = stub('dialog-title')
export const DialogTrigger = stub('dialog-trigger')
export const AlertDialog = stub('alert-dialog')
export const AlertDialogAction = stub('alert-dialog-action')
export const AlertDialogCancel = stub('alert-dialog-cancel')
export const AlertDialogContent = stub('alert-dialog-content')
export const AlertDialogDescription = stub('alert-dialog-description')
export const AlertDialogFooter = stub('alert-dialog-footer')
export const AlertDialogHeader = stub('alert-dialog-header')
export const AlertDialogTitle = stub('alert-dialog-title')
export const AlertDialogTrigger = stub('alert-dialog-trigger')
export const Table = stub('table')
export const TableHeader = stub('table-header')
export const TableBody = stub('table-body')
export const TableRow = stub('table-row')
export const TableHead = stub('table-head')
export const TableCell = stub('table-cell')
export const Popover = stub('popover')
export const PopoverTrigger = stub('popover-trigger')
export const PopoverContent = stub('popover-content')
export const PopoverHeader = stub('popover-header')
export const PopoverTitle = stub('popover-title')
export const PopoverDescription = stub('popover-description')
