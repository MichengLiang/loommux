/*
 * 一格的输出：一串分段，字与图按先后（docs/explanation/output.rst 的“存：一串分段”）。字原样，带着程序写的转义码；图是带着
 * 位图的那条展示交来的整个 bundle。这里是页面一侧的两种取法：终端的原文（数行数、字数、判空用它），与按模态归成的块
 * （画的时候用它）。规则照 loommux/contract/segments.py，那边改了这里要跟着改。
 */

/** 一张图：展示交来的整个 bundle（MIME 类型到内容）。 */
interface Display {
  data: Record<string, unknown>
}

export type Segment = string | Display

/** 位图与挑选的次序，同 contract/segments.py 的 BITMAPS：一个 bundle 带着几种时挑排在前面的那一种。 */
const BITMAPS = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'] as const

/** 画出来的一块：一段字，或一张图（base64 原样，alt 是它的占位符）。 */
export type Block =
  | { kind: 'text'; text: string }
  | { kind: 'image'; mime: string; data: string; alt: string }

/** 状态上读到的值交来时是 unknown：不是一串时当作还没有输出。 */
export function segmentsOf(value: unknown): Segment[] {
  return Array.isArray(value) ? (value as Segment[]) : []
}

/** 一张图在终端里的样子：它的 text/plain 加一个换行；没有时写它带的位图的 MIME 类型。 */
function placeholder(display: Display): string {
  const text = display.data['text/plain']
  if (typeof text === 'string') return `${text}\n`
  const mime =
    BITMAPS.find((each) => each in display.data) ?? Object.keys(display.data)[0] ?? 'display'
  return `<${mime}>\n`
}

/** 一串在终端里的原文：图换成占位符，字原样。 */
export function terminal(parts: readonly Segment[]): string {
  return parts.map((part) => (typeof part === 'string' ? part : placeholder(part))).join('')
}

/** 按模态归块：连续的字合成一块，每张图自成一块；挑不出位图的图段取占位符并进字。不出空的字块。 */
export function blocks(parts: readonly Segment[]): Block[] {
  const result: Block[] = []
  let text = ''
  for (const part of parts) {
    const mime =
      typeof part === 'string'
        ? undefined
        : BITMAPS.find((each) => typeof part.data[each] === 'string')
    if (typeof part === 'string' || mime === undefined) {
      text += typeof part === 'string' ? part : placeholder(part)
      continue
    }
    if (text !== '') result.push({ kind: 'text', text })
    text = ''
    result.push({
      kind: 'image',
      mime,
      data: part.data[mime] as string,
      alt: placeholder(part).trimEnd(),
    })
  }
  if (text !== '') result.push({ kind: 'text', text })
  return result
}

/**
 * 一串的最后 count 行：照终端的原文数行，一张图算它占位符的那一行。折叠历史里很长的一格时用它，图仍在它原来的位置上。
 */
export function tail(parts: readonly Segment[], count: number): Segment[] {
  const kept: Segment[] = []
  let left = count
  for (let index = parts.length - 1; index >= 0 && left > 0; index -= 1) {
    const part = parts[index]
    if (typeof part !== 'string') {
      kept.unshift(part)
      left -= 1
      continue
    }
    const rows = part.split('\n')
    // 末尾的换行只是最后一行的收尾，不多算一行（同 lines.ts）。
    const closed = rows[rows.length - 1] === ''
    if (closed) rows.pop()
    const taken = rows.slice(-left)
    left -= taken.length
    kept.unshift(taken.join('\n') + (closed ? '\n' : ''))
  }
  return kept
}

/** 从第 count 行后面切成两半：照终端的原文数行，一张图算它占位符的那一行。 */
export function cut(parts: readonly Segment[], count: number): [Segment[], Segment[]] {
  let left = count
  for (const [index, part] of parts.entries()) {
    if (left === 0) return [parts.slice(0, index), parts.slice(index)]
    if (typeof part !== 'string') {
      left -= 1
      continue
    }
    let at = 0
    while (left > 0) {
      const end = part.indexOf('\n', at)
      if (end < 0) break
      at = end + 1
      left -= 1
    }
    if (left === 0 && at < part.length)
      return [
        [...parts.slice(0, index), part.slice(0, at)],
        [part.slice(at), ...parts.slice(index + 1)],
      ]
  }
  return [[...parts], []]
}
