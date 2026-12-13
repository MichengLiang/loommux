import { Button } from '@/components/ui/button'
import { useSettings } from '@/settings/context'
import { DEFAULTS, type Settings, sameSetting } from '@/settings/schema'

import { CONTROL_GROUPS } from './control-groups'

/** 说清管到哪里：下面应用自己的几组不归它。 */
const SCOPE = CONTROL_GROUPS.map((group) => group.title).join('、')

const dirty = (settings: Settings) =>
  (Object.keys(DEFAULTS) as (keyof Settings)[]).some(
    (key) => !sameSetting(settings[key], DEFAULTS[key]),
  )

export function Reset() {
  const { settings, reset } = useSettings()

  return (
    <footer className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t pt-8">
      {/* 变体与尺寸由 Button 自己输出（index.css 的禁用与字号规则靠它们认按钮）。 */}
      <Button variant="outline" onClick={reset} disabled={!dirty(settings)}>
        恢复默认
      </Button>
      <span className="text-muted-foreground text-sm">{`${SCOPE}回到默认值`}</span>
    </footer>
  )
}
