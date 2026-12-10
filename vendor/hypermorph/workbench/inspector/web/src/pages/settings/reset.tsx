import { Button } from '@/components/ui/button'
import { useSettings } from '@/settings/context'
import { DEFAULTS, type Settings, sameSetting } from '@/settings/schema'

const dirty = (settings: Settings) =>
  (Object.keys(DEFAULTS) as (keyof Settings)[]).some(
    (key) => !sameSetting(settings[key], DEFAULTS[key]),
  )

export function Reset() {
  const { settings, reset } = useSettings()
  const changed = dirty(settings)

  return (
    <footer className="flex items-center gap-4 border-t pt-8">
      {/* data-variant / data-size 让 index.css 认出它是哪种按钮（README「焦点、禁用与小字号」）。 */}
      <Button
        variant="outline"
        data-variant="outline"
        data-size="default"
        onClick={reset}
        disabled={!changed}
      >
        恢复默认
      </Button>
      <span className="text-muted-foreground text-sm">
        {changed ? '有改动。刷新不会丢。' : '当前就是默认值。'}
      </span>
    </footer>
  )
}
