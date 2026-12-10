import { type Content, contentUrl, uploadContent } from '@hypermorph/state'
import { useEffect, useRef, useState } from 'react'
import { Input } from '@/components/ui/input'
import { Progress } from '@/components/ui/progress'
import { mediaKind, sizeText } from './media'
import { useBaseUrl } from './watching'

/*
 * file 形状（一份 Content）的两种画法：值按类型显示，参数是一个文件选择框。
 *
 * 字节不进表单。选中文件先送进服务的内容仓（@hypermorph/state 的 uploadContent），交回的 Content 才是参数的值，
 * 提交照常走命令（persistence 的“二进制的值”）。所以上传失败是这个输入框自己的事，说在它下面；命令还没发出。
 *
 * 取回的地址由 contentUrl 照值拼出，前缀是 WatchProvider 的 baseUrl：页面挂在子路径下时，内容路由也在那里。
 */

/**
 * 一份内容的显示：图片画缩略图（点开看原图），声音与视频画带控件的播放器，其余是下载链接。
 *
 * 播放器给定宽、再以 max-w-full 封顶：它常站在映射或记录的值列里，列有多宽由卡片决定（检查器的面板约 360px，值列
 * 只剩两百来像素）。封顶让它随列变窄、不越出卡片；Chromium 在窄处收起时间，留下播放、进度与音量。
 */
export function FileValue({ value }: { value: Content }) {
  const url = contentUrl(value, { baseUrl: useBaseUrl() })
  const label = `${value.media_type} · ${sizeText(value.size)}`
  switch (mediaKind(value.media_type)) {
    case 'image':
      return (
        <a href={url} target="_blank" rel="noreferrer" className="inline-block max-w-full rounded-md focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none">
          <img src={url} alt={label} loading="lazy" className="max-h-32 max-w-full rounded-md border object-contain" />
        </a>
      )
    case 'audio':
      // biome-ignore lint/a11y/useMediaCaption: 字节是用户自己交来的，没有字幕轨可挂。
      return <audio controls preload="metadata" src={url} aria-label={label} className="h-10 w-72 max-w-full" />
    case 'video':
      // biome-ignore lint/a11y/useMediaCaption: 字节是用户自己交来的，没有字幕轨可挂。
      return <video controls preload="metadata" src={url} aria-label={label} className="max-h-48 w-80 max-w-full rounded-md bg-muted" />
    default:
      return (
        <a href={url} download className="text-sm underline underline-offset-4 wrap-anywhere">
          下载 {label}
        </a>
      )
  }
}

/**
 * 文件选择框：选中即上传，上传时显示进度，拿到的 Content 交给 ``onChange``，并在框下预览。重新选择会中止还在途中的
 * 那一次；框被卸下（关掉表单）时同样中止。没有选或上传失败时值是 ``undefined``：没给。
 */
export function FileInput({
  id,
  value,
  onChange,
  onBlur,
  inputRef,
  described,
}: {
  id: string
  value: unknown
  onChange: (value: unknown) => void
  onBlur: () => void
  inputRef: (element: HTMLElement | null) => void
  described: { 'aria-invalid'?: boolean; 'aria-describedby'?: string }
}) {
  const baseUrl = useBaseUrl()
  const [progress, setProgress] = useState<number | null>(null)
  const [failure, setFailure] = useState<string | null>(null)
  const flight = useRef<AbortController | null>(null)
  useEffect(() => () => flight.current?.abort(), [])

  const pick = async (file: File | undefined) => {
    flight.current?.abort()
    setFailure(null)
    onChange(undefined)
    if (file === undefined) return
    const controller = new AbortController()
    flight.current = controller
    setProgress(0)
    try {
      const content = await uploadContent(file, {
        baseUrl,
        signal: controller.signal,
        onProgress: ({ loaded, total }) => setProgress(total > 0 ? (loaded / total) * 100 : 0),
      })
      if (!controller.signal.aborted) onChange(content)
    } catch (error) {
      if (!controller.signal.aborted) setFailure(uploadFailure(error))
    } finally {
      if (flight.current === controller) {
        flight.current = null
        setProgress(null)
      }
    }
  }

  const failureId = `${id}-upload`
  const describedBy = [described['aria-describedby'], failure === null ? undefined : failureId].filter(Boolean).join(' ')
  return (
    <div className="grid min-w-0 gap-2">
      <Input
        id={id}
        ref={inputRef}
        type="file"
        onChange={(event) => void pick(event.target.files?.[0])}
        onBlur={onBlur}
        aria-invalid={described['aria-invalid'] || failure !== null || undefined}
        aria-describedby={describedBy || undefined}
      />
      {progress !== null && (
        <Progress
          value={progress}
          className="h-2 w-full *:data-[slot=progress-track]:h-full"
          aria-label="上传进度"
        />
      )}
      {isContent(value) && <FileValue value={value} />}
      {failure !== null && (
        <p id={failureId} role="alert" className="text-sm text-destructive">
          {failure}
        </p>
      )}
    </div>
  )
}

/*
 * 服务端的拒绝带着原因（例如交上去的类型不是 type/subtype），照原话说；没收到回答时不知道字节到了没有，
 * 重传是安全的：同样的字节交回同一个 Content。
 */
function uploadFailure(error: unknown): string {
  if (error instanceof Error && error.name === 'RemoteCommandError') return `上传被拒：${error.message}`
  return '上传没有收到回答，再选一次这个文件就会重传'
}

function isContent(value: unknown): value is Content {
  return typeof value === 'object' && value !== null && 'sha256' in value && 'media_type' in value
}
