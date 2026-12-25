import { cn } from 'cn'

/**
 * 三选一以内用分段控件，比下拉好：一眼看全，一次点击。
 *
 * 底下是原生的 radio：方向键换项、Tab 只停一次、读屏念出第几项，都由浏览器提供；给按钮贴
 * role="radio" 只得到名字，这些行为要自己写（lint 的 jsx-a11y/prefer-tag-over-role 也拦这一种）。
 *
 * 选中托起（背景色的面 + 描边 + 轻阴影），悬停压暗（--press），与侧栏导航同一套状态，明暗方向相反
 * （showhouse 的 02 号书 :ref:`选中与悬停`）。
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
    <fieldset className="bg-muted/60 flex flex-wrap gap-0.5 rounded-lg p-0.5">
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
                : 'text-muted-foreground hover:bg-press hover:text-foreground',
            )}
          >
            {/*
              input 透明地铺满整个 label：指针点到哪一格，命中的就是那一格的 input。
              用 sr-only 缩成 1px 时，点下去落在 label 上，人和 Playwright 都会点不中。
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
