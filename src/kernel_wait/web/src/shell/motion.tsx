import { MotionConfig } from 'motion/react'
import type { ReactNode } from 'react'

import { useSettings } from '@/settings/context'

/**
 * 壳里声明式 Motion 动画的共同设定：减弱与否、时长与曲线。
 *
 * 它属于壳而不属于组合根：读的是壳的设置，写的是壳的动效令牌，拷走壳的应用不必在
 * 自己的 App.tsx 里再接一次。与 index.css 的 --dur-move、--ease-standard 同一组数
 * （Motion 读不到 CSS 变量），两处一起改。设置页选了「减弱」时一律直接到位；
 * 否则跟随系统的减少动态效果偏好。侧栏的命令式弹簧另读 CSS 的减弱标记。
 */
export function ShellMotion({ children }: { children: ReactNode }) {
  const { settings } = useSettings()
  return (
    <MotionConfig
      reducedMotion={settings.motion === 'reduced' ? 'always' : 'user'}
      transition={{ duration: 0.24, ease: [0.2, 0, 0, 1] }}
    >
      {children}
    </MotionConfig>
  )
}
