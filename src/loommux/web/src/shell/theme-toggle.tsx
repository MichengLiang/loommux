import { Moon, Sun } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useDark, useSettings } from '@/settings/context'

export function ThemeToggle() {
  // 主题的唯一真相在设置里；这个按钮只是它的一个快捷方式。
  const { set } = useSettings()
  const dark = useDark()

  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label={dark ? '切换到浅色' : '切换到深色'}
      onClick={() => set('theme', dark ? 'light' : 'dark')}
    >
      {dark ? <Sun /> : <Moon />}
    </Button>
  )
}
