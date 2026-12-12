import { Button } from '@/components/ui/button'
import { useSettings } from '@/settings/context'
import { DEFAULTS, type Settings, sameSetting } from '@/settings/schema'

const dirty = (settings: Settings) =>
  (Object.keys(DEFAULTS) as (keyof Settings)[]).some(
    (key) => !sameSetting(settings[key], DEFAULTS[key]),
  )

export function Reset() {
  const { settings, reset } = useSettings()

  return (
    <footer className="border-t pt-8">
      {/* 变体与尺寸由 Button 自己输出（index.css 的禁用与字号规则靠它们认按钮）。 */}
      <Button variant="outline" onClick={reset} disabled={!dirty(settings)}>
        恢复默认
      </Button>
    </footer>
  )
}
