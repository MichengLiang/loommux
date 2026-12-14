/*
 * 一串分段按行画：一行字照程序自己的颜色，一张图也算一行，按先后（docs/explanation/output.rst 的“取：各扇门各取所需”）。输出只画
 * 看得见的几行，所以要先知道一共几行、第几行是什么。
 */
import { useMemo, useState } from 'react'

import { ansiReader, type Line } from '@/components/live/ansi'

import { type Block, blocks, type Segment } from './segments'

type Picture = Extract<Block, { kind: 'image' }>
export type Row = Line | Picture

export const isPicture = (row: Row): row is Picture => !Array.isArray(row)

/**
 * 跟着一串正在长的分段读，每次收到此刻的整串。每块字各有一个读法，只解析新长出来的一截；没变的行交回同一个数组，画的时候据此
 * 跳过。颜色会跨行延续，所以从头解析，不从看得见的那一行开始。
 */
function rowReader(): (parts: readonly Segment[]) => Row[] {
  const readers: ReturnType<typeof ansiReader>[] = []
  return (parts) =>
    blocks(parts).flatMap((block, index): Row[] => {
      if (block.kind === 'image') return [block]
      const lines = (readers[index] ??= ansiReader())(block.text)
      // 末尾那一个换行只是最后一行的收尾，不多画一行空的（lines.ts）。
      return lines.at(-1)!.length === 0 ? lines.slice(0, -1) : lines
    })
}

/** 看见的字，不带颜色码；一张图写它的名字。复制出去是给人读的。 */
export const plainText = (parts: readonly Segment[]) =>
  rowReader()(parts)
    .map((row) => (isPicture(row) ? row.alt : row.map(({ text }) => text).join('')))
    .join('\n')

export function useRows(parts: readonly Segment[]): readonly Row[] {
  const [read] = useState(rowReader)
  return useMemo(() => read(parts), [read, parts])
}
