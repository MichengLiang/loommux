import { useCallback, useEffect } from 'react'

/**
 * 「正在拖拽」这一个开关：拖拽期间接缝换成 ring 色（index.css）。
 *
 * 单独成文件是因为它有自己的生命周期（pointerdown 开始、pointerup / pointercancel
 * 收尾，指针在窗口外松开也要收）。只认接缝上的 pointerdown，不认 onLayoutChange：
 * 命令式开合也会让 layout 变化，那不是拖拽。
 */
export function useDragFlag(): () => void {
  const beginDrag = useCallback(() => {
    document.documentElement.dataset.resizing = ''
  }, [])

  useEffect(() => {
    const release = () => delete document.documentElement.dataset.resizing
    window.addEventListener('pointerup', release)
    window.addEventListener('pointercancel', release)
    return () => {
      window.removeEventListener('pointerup', release)
      window.removeEventListener('pointercancel', release)
    }
  }, [])

  return beginDrag
}
