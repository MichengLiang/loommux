/*
 * 一串分段画出来：连续的字交给终端输出的件（照程序自己的颜色），图画成 <img>，按先后（docs/explanation/output.rst 的
 * “取：各扇门各取所需”）。图按原尺寸，最宽到容器为止：看哪一块、多大，是写代码的人在 kernel 里定好再 display 的。
 */
import { Terminal } from '@/components/live/ansi'

import { blocks, type Segment } from './segments'

export function Parts({ parts }: { parts: readonly Segment[] }) {
  /*
   * 按位置作 key：输出只在末尾长，前面的块不变，最后那一块字接着长时还是同一个终端件，它只解析新长出来的一截。
   */
  return blocks(parts).map((block, index) =>
    block.kind === 'text' ? (
      <Terminal key={index} text={block.text} framed={false} />
    ) : (
      <img
        key={index}
        src={`data:${block.mime};base64,${block.data}`}
        alt={block.alt}
        className="my-2 block h-auto max-w-full"
      />
    ),
  )
}
