export type MediaKind = 'image' | 'audio' | 'video' | 'download'

/*
 * 一份内容怎样给人看，只看它的 media_type：图片、声音、视频各有浏览器自己的元素，其余给一个下载链接。
 * 不依赖 React，Node 的单元测试直接读它。
 */

export function mediaKind(mediaType: string): MediaKind {
  const top = mediaType.split('/')[0]
  return top === 'image' || top === 'audio' || top === 'video' ? top : 'download'
}

const UNITS = ['B', 'KB', 'MB', 'GB', 'TB']

/** 给人读的大小：按 1024 进位，三位有效数字以内。 */
export function sizeText(size: number): string {
  let value = size
  let unit = 0
  while (value >= 1024 && unit < UNITS.length - 1) {
    value /= 1024
    unit += 1
  }
  const digits = unit === 0 || value >= 100 ? 0 : value >= 10 ? 1 : 2
  return `${Number(value.toFixed(digits))} ${UNITS[unit]}`
}
