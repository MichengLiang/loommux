import type { ToastObject } from '@base-ui/react/toast'
import { type FocusEvent, useEffect, useRef } from 'react'

import {
  Toast,
  ToastClose,
  ToastContent,
  ToastProvider,
  ToastTitle,
  ToastViewport,
  useToastManager,
} from '@/components/ui/toast'

import { dismiss, manager, type Notice } from './notify'
import { NOTICE } from './open-dialog'

/**
 * 进货的样子是叠起来的一摞，新的盖住旧的。这里一类只有一条，都要看得见：竖着排，先来的停在最下面，后来的加在上面，
 * 正要点的那一条不挪。时长接到令牌上，减弱动效时直接到位。
 */
const FLOWING = [
  'relative mt-3 h-auto rounded-xl [interpolate-size:allow-keywords] data-expanded:h-auto',
  '[--offset-y:var(--toast-swipe-movement-y)] [transform:translateX(var(--toast-swipe-movement-x))_translateY(var(--offset-y))]',
  '[transition:transform_var(--dur-move)_var(--ease-standard),opacity_var(--dur-move)_var(--ease-standard),height_var(--dur-move)_var(--ease-standard),margin_var(--dur-move)_var(--ease-standard)]',
  'data-starting-style:opacity-0 data-starting-style:[transform:translateY(1rem)]',
  'data-ending-style:mt-0 data-ending-style:h-0 data-ending-style:opacity-0',
  '[&[data-ending-style]:not([data-limited]):not([data-swipe-direction])]:[transform:none]',
].join(' ')

function NoticeBar({ toast }: { toast: ToastObject<Pick<Notice, 'icon' | 'link'>> }) {
  const { icon, link } = toast.data!
  return (
    <Toast
      toast={toast}
      className={FLOWING}
      // Esc 关的是焦点所在的这一条，不让底下开着的对话框也听到。
      onKeyDown={(event) => {
        if (event.key === 'Escape') event.stopPropagation()
      }}
    >
      <ToastContent className="items-start p-3 data-behind:opacity-100">
        <span className="flex h-6 items-center">{icon}</span>
        <div className="min-w-0 flex-1 text-sm">
          {/* 缺省是 h2：它浮在每一页上，不是哪一页的一节。 */}
          <ToastTitle render={<p />} className="leading-6 wrap-anywhere" />
          {/* 去的是另一个地址，所以是链接；ToastAction 换上 <a>，读屏软件念成按钮。 */}
          <a
            href={link.href}
            onClick={() => dismiss(toast.id)}
            className="text-muted-foreground hover:text-foreground inline-flex min-h-6 items-center underline underline-offset-4 transition-colors"
          >
            {link.label}
          </a>
        </div>
        {/* 缺省时只在展开以后读屏才找得到它：那是给叠着的。 */}
        <ToastClose aria-label="关掉" title="关掉" aria-hidden={false} />
      </ToastContent>
    </Toast>
  )
}

/**
 * 焦点从哪里走进来的，这一条收走时还回那里。按 F6 走进来的 Base UI 自己会还；用 Tab、用鼠标的它不管，焦点就跟着这一条
 * 没有了。
 */
function NoticeList() {
  const { toasts } = useToastManager<Pick<Notice, 'icon' | 'link'>>()
  const from = useRef<HTMLElement>(null)
  useEffect(() => {
    if (document.activeElement?.closest(`${NOTICE}[data-ending-style]`))
      from.current?.focus({ preventScroll: true })
  }, [toasts])
  const onFocus = ({ relatedTarget }: FocusEvent) => {
    if (relatedTarget?.closest(NOTICE)) return
    from.current = relatedTarget instanceof HTMLElement ? relatedTarget : null
  }
  return (
    <div onFocus={onFocus}>
      {/* 新的在前，竖着排就是新的在上。 */}
      {toasts.map((toast) => (
        <NoticeBar key={toast.id} toast={toast} />
      ))}
    </div>
  )
}

/** 提示条（showhouse 的 02 号书 :ref:`提示条`）：交给 AppShell 的 notices，用 notify 说一声。 */
export function Notices() {
  return (
    <ToastProvider toastManager={manager} limit={Number.POSITIVE_INFINITY}>
      <ToastViewport aria-label="提示条" className="absolute flex flex-col">
        <NoticeList />
      </ToastViewport>
    </ToastProvider>
  )
}
