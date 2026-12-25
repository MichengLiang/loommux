import { motion } from 'motion/react'
import { useState } from 'react'

/**
 * 「你在这里」的记号：当前导航项左缘的一根条，换页时从旧项滑到新项。
 *
 * layoutId 让 Motion 在旧项与新项之间补间：它只测量并移动这一个元素，可以被打断——
 * 快速连点时，条从此刻所在的位置转向新目标。整页快照式的 View Transition 在过渡期间
 * 整页接不住点击，所以不用它（showhouse 的 02 号书 :ref:`选中与悬停`）。
 *
 * 它要放在菜单按钮的旁边而不是里面：按钮带 overflow-hidden（收起成图标时靠它裁掉文字），
 * 放进去的话，条一离开新按钮的边界就会被裁掉。拉伸只在布局动画开始时播放，
 * 打开页面时条直接出现。
 *
 * 一个 id 是一根条：侧栏与页内大纲各有自己的，条不会从一列滑到另一列。
 */
export function NavIndicator({ id = 'nav-indicator' }: { id?: string }) {
  const [moving, setMoving] = useState(false)
  return (
    <motion.span
      layoutId={id}
      aria-hidden="true"
      onLayoutAnimationStart={() => setMoving(true)}
      onLayoutAnimationComplete={() => setMoving(false)}
      className="pointer-events-none absolute inset-y-2 left-0 w-0.5"
    >
      <span
        data-moving={moving || undefined}
        className="nav-indicator bg-sidebar-foreground block size-full rounded-full"
      />
    </motion.span>
  )
}
