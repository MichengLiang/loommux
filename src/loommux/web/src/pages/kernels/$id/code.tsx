/* 一格的代码，照 Python 上色。引擎与文字里的代码块同一个（components/live/grammar.tsx），没装好之前先画不带颜色的，字不挪。 */
import { code, type HighlightResult } from '@streamdown/code'
import { type CSSProperties, Fragment, useEffect, useState } from 'react'

import { SHARES } from './shares'

const THEMES = code.getThemes()

type Token = HighlightResult['tokens'][number][number]

/** 引擎给的是明暗两个颜色：浅色在 color，深色在 --shiki-dark。 */
function colored({ htmlStyle }: Token): CSSProperties | undefined {
  const light = htmlStyle?.color
  if (light === undefined) return undefined
  return { color: `light-dark(${light}, ${htmlStyle?.['--shiki-dark'] ?? light})` }
}

export function Code({ text }: { text: string }) {
  const [tokens, setTokens] = useState<{ text: string; lines: HighlightResult['tokens'] } | null>(
    null,
  )
  useEffect(() => {
    let alive = true
    const put = (result: HighlightResult) => alive && setTokens({ text, lines: result.tokens })
    const ready = code.highlight({ code: text, language: 'python', themes: THEMES }, put)
    if (ready !== null) put(ready)
    return () => {
      alive = false
    }
  }, [text])
  return (
    <section
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- 里面没有可聚焦的东西，不聚焦它，只用键盘的人滚不动。
      tabIndex={0}
      aria-label="代码"
      className={`min-h-0 overflow-y-auto px-3 py-2 group-data-[compare=beside]/compare:flex-1 focus-visible:outline-offset-[-2px]! ${SHARES.code}`}
    >
      <pre className="font-mono text-sm leading-relaxed wrap-anywhere whitespace-pre-wrap">
        {tokens?.text === text
          ? tokens.lines.map((line, row) => (
              <Fragment key={row}>
                {row > 0 && '\n'}
                {line.map((token, index) => (
                  <span key={index} style={colored(token)}>
                    {token.content}
                  </span>
                ))}
              </Fragment>
            ))
          : text}
      </pre>
    </section>
  )
}
