import { cn } from 'cn'

/**
 * 三选一以内用分段控件，比下拉好：一眼看全，一次点击。
 *
 * 底下是**真的 radio**，不是给按钮贴 role="radio"。贴角色只借到了名字，借不到行为：
 * 原生单选组的 ↑↓ 换项、Tab 只停一次、读屏念「1 of 3」，都写在浏览器里，不用实现。
 * 这也是那条 jsx-a11y/prefer-tag-over-role 想说的：能交给平台的就别自己搭。
 *
 * 状态语言照 skill 的规矩分两条通道——选中是**持久态**，用抬升（白底 + 描边 +
 * 轻阴影）；悬停是**瞬态**，只用一点亮度。两者方向相反，不会糊成一片。
 */
export function Segmented<T extends string | number>({
  name,
  options,
  value,
  onChange,
}: {
  name: string
  options: readonly { value: T; label: string }[]
  value: T
  onChange: (value: T) => void
}) {
  return (
    /* fieldset + legend 就是分组本身的语义，不用再造一个 role="radiogroup"。 */
    <fieldset className="bg-muted/60 flex gap-0.5 rounded-lg p-0.5">
      <legend className="sr-only">{name}</legend>
      {options.map((option) => {
        const active = option.value === value
        return (
          <label
            key={String(option.value)}
            className={cn(
              'relative cursor-pointer rounded-md px-3 py-1.5 text-sm transition-colors',
              // 焦点环画在 label 上，真正收焦点的是铺满 label 的 input。
              'has-[:focus-visible]:ring-ring has-[:focus-visible]:ring-2',
              active
                ? 'bg-background text-foreground ring-border shadow-sm ring-1'
                : 'text-muted-foreground hover:bg-background/60',
            )}
          >
            {/*
              input 铺满整个 label，不是 sr-only 藏到角落：指针点到哪一格，命中的
              就是那一格的 input。藏成 1px 的话点下去会被 label 挡住——这不是测试的
              毛病，是真人也会点不中的毛病（Playwright 只是先把它说出来）。
            */}
            <input
              type="radio"
              name={name}
              value={String(option.value)}
              checked={active}
              onChange={() => onChange(option.value)}
              className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
            />
            {option.label}
          </label>
        )
      })}
    </fieldset>
  )
}
