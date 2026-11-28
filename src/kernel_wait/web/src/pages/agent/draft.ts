import { useState } from 'react'

/*
 * 这一页上的草稿：写了一半的代码，与选中的那个 kernel。
 *
 * sessionStorage 而不是 localStorage：草稿是「这一次正在做的事」，不是设置。它该在这一个标签页的
 * 会话里活着（刷页面、点侧栏切走再回来都不丢），关掉标签页就该清掉；同一台机器上开几个标签页，
 * 各写各的也不该互相覆盖。设置住 localStorage（settings/store.ts）、家具住 localStorage
 * （shell-prefs.ts），这是第三种寿命，所以是第三个存储。
 *
 * 隐私模式下 sessionStorage 会抛，与 settings/store.ts 同一个取舍：那一屏里草稿仍然可用，只是
 * 不跨刷新。两个键都以应用前缀起头，与 storage-key.ts 同一个风格。
 */
const NAMESPACE = 'kernel-wait'
export const SOURCE_DRAFT = `${NAMESPACE}:agent-source`
export const KERNEL_DRAFT = `${NAMESPACE}:agent-kernel`

function read<T>(key: string): T | null {
  try {
    const raw = sessionStorage.getItem(key)
    return raw === null ? null : (JSON.parse(raw) as T)
  } catch {
    return null
  }
}

function write(key: string, value: unknown) {
  try {
    sessionStorage.setItem(key, JSON.stringify(value))
  } catch {
    // 隐私模式下会抛；草稿活在这一屏里也够用。
  }
}

/** 一个草稿值：初值从会话存储里取，每次改都写回去。调用点不碰 try/catch。 */
export function useDraft<T>(key: string, fallback: T) {
  const [value, setValue] = useState<T>(() => read<T>(key) ?? fallback)
  const put = (next: T) => {
    setValue(next)
    write(key, next)
  }
  return [value, put] as const
}
