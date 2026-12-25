import { useMemo, useState } from 'react'

import {
  Combobox,
  ComboboxChip,
  ComboboxChips,
  ComboboxChipsInput,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxItem,
  ComboboxList,
  ComboboxValue,
  useComboboxAnchor,
} from '@/components/ui/combobox'

/**
 * 列表型旋钮：shadcn 官方 Combobox 的多选 chips，不自己写标签输入。
 *
 * 下拉里是建议；不在建议里的新值，把人敲的字经 normalize 整理以后作为一项放进 items，排在最前，
 * autoHighlight 让回车就收下它。Base UI 的 Combobox 文档里没有“可创建新项”的写法，这是照它的
 * items / filter 两个属性搭出来的。过滤也先经 normalize 整理再比：人敲的写法与存储的写法不同时，建议照样留着。
 */
export function ListInput({
  name,
  suggestions,
  normalize,
  value,
  onChange,
}: {
  name: string
  suggestions: readonly string[]
  normalize: (input: string) => string | null
  value: readonly string[]
  onChange: (value: string[]) => void
}) {
  const anchor = useComboboxAnchor()
  const [input, setInput] = useState('')
  const typed = input.trim() === '' ? null : normalize(input)
  const items = useMemo(() => {
    const known = [...new Set([...value, ...suggestions])]
    return typed === null || known.includes(typed) ? known : [typed, ...known]
  }, [value, suggestions, typed])
  const isNew = (item: string) => !value.includes(item) && !suggestions.includes(item)

  return (
    <Combobox
      multiple
      autoHighlight
      items={items}
      value={[...value]}
      onValueChange={(next) => {
        onChange(next)
        setInput('')
      }}
      inputValue={input}
      onInputValueChange={setInput}
      filter={(item, query) =>
        query.trim() === '' || item.includes(normalize(query) ?? query.trim())
      }
    >
      <ComboboxChips ref={anchor} className="w-64 max-w-full">
        <ComboboxValue>
          {(values: string[]) =>
            values.map((item) => (
              <ComboboxChip key={item} aria-label={item}>
                {item}
              </ComboboxChip>
            ))
          }
        </ComboboxValue>
        {/* 点击目标不小于 24px：进货的输入框只有一行字高。 */}
        <ComboboxChipsInput aria-label={name} placeholder="添加…" className="h-6" />
      </ComboboxChips>
      <ComboboxContent anchor={anchor}>
        <ComboboxEmpty>没有能加的项</ComboboxEmpty>
        <ComboboxList>
          {(item: string) => (
            <ComboboxItem key={item} value={item}>
              {isNew(item) ? `添加 ${item}` : item}
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  )
}
