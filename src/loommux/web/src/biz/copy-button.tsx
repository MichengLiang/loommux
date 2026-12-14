import { Check, Copy, X } from 'lucide-react'
import { useEffect, useState } from 'react'

import { Button } from '@/components/ui/button'

const FACES = {
  idle: { icon: Copy, says: null },
  copied: { icon: Check, says: '已复制' },
  failed: { icon: X, says: '没有复制成' },
} as const

/** 整份复制，放在那一块的标题行右边；样子同代码块自带的那一个。 */
export function CopyButton({
  label,
  text,
}: {
  /** 读屏软件念的名字，例如“复制输出”。 */
  label: string
  /** 按下才算：输出可能有几万行，还一直在长。 */
  text: () => string
}) {
  const [face, setFace] = useState<keyof typeof FACES>('idle')
  useEffect(() => {
    if (face === 'idle') return
    const timer = setTimeout(() => setFace('idle'), 2000)
    return () => clearTimeout(timer)
  }, [face])
  // 浏览器只在安全的来源（https 与本机）给剪贴板；局域网里用 http 打开时没有它。
  if (!('clipboard' in navigator)) return null
  const { icon: Icon, says } = FACES[face]
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={says ?? label}
      className="shrink-0 [&_svg]:size-3.5"
      onClick={() =>
        void navigator.clipboard.writeText(text()).then(
          () => setFace('copied'),
          () => setFace('failed'),
        )
      }
    >
      <Icon />
    </Button>
  )
}
