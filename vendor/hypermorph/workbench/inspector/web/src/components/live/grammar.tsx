import { cjk } from '@streamdown/cjk'
import { code } from '@streamdown/code'
import type { ComponentProps } from 'react'
import { type Components, type ControlsConfig, Streamdown, type StreamdownTranslations } from 'streamdown'
import { Terminal, TerminalLine } from './ansi'
import type { ValueProps } from './matching'
import { Following } from './shape-value'

/*
 * 标了文法的文字（Language 标记）：交给认得这种文法的引擎去解释（docs/explanation/matching/statements.rst 的
 * “原料，加一个解释者的名字”）。引擎是 streamdown：它是为一句句流进来的 Markdown 做的，没闭合的代码块、半截的
 * 强调在中途也排得对，伙伴说话时的追加文字正是这样到达的；代码高亮用它的 shiki 插件，中文里贴着标点的强调
 * （**粗体**后面紧跟汉字）要它的 cjk 插件才认。
 *
 * markdown 照它排版；别的文法只要高亮引擎认得，就包成一个围栏代码块交给同一个引擎，高亮的样子处处一致；认不得的
 * 照实显示：一块等宽文字，角上写着文法的名字（defaults.rst 的“没人认领的名字照实显示”）。
 *
 * ansi（终端输出）不经这个引擎：它的颜色由程序自己的转义码给出，由 ansi.tsx 拆开、照它画（defaults.rst 的“终端输出”
 * 写着 streamdown 的高亮与 shiki 的 ansi 各漏在哪）。
 *
 * 应用的样式要让 Tailwind 扫到 streamdown 自己用的类名（它在 node_modules 里，自动扫描不进去）：在应用的样式入口里
 * 写 @source 指向 streamdown、@streamdown/code 与 @streamdown/cjk 的 dist（见 registry.json 的 docs）。
 */

const plugins = { code, cjk }

// 代码块只留复制；下载、表格与图表的控件这里用不上。追加的文字本身就是一块滚动区，代码块与表格不再自带限高与滚动。
const controls: ControlsConfig = { code: { copy: true, download: false }, table: false, mermaid: false, image: false }
const translations: Partial<StreamdownTranslations> = { copyCode: '复制代码', copied: '已复制' }

// 面板里的一段文字不是一整页文章：标题收在正文附近的几档（中文不小于 14px），不用 streamdown 默认的 30px 大标题。
const heading = (Tag: 'h1' | 'h2' | 'h3' | 'h4' | 'h5' | 'h6', className: string) =>
  function Heading({ node: _, ...props }: ComponentProps<typeof Tag> & { node?: unknown }) {
    return <Tag {...props} className={`mt-4 mb-2 font-semibold first:mt-0 ${className}`} />
  }
const components: Components = {
  h1: heading('h1', 'text-lg'),
  h2: heading('h2', 'text-base'),
  h3: heading('h3', 'text-sm'),
  h4: heading('h4', 'text-sm'),
  h5: heading('h5', 'text-sm'),
  h6: heading('h6', 'text-sm'),
}

const MARKDOWN = new Set(['markdown', 'md'])
const ANSI = 'ansi'

// 文法的名字是开放的字符串；问引擎认不认得它，参数就照引擎自己的写法。
type Grammar = Parameters<typeof code.supportsLanguage>[0]

/** 一段文字包进围栏代码块：围栏比正文里最长的一串反引号还长，正文里的反引号不会提前合上它。 */
function fenced(name: string, text: string): string {
  const longest = Math.max(0, ...Array.from(text.matchAll(/`+/g), (run) => run[0].length))
  const fence = '`'.repeat(Math.max(3, longest + 1))
  return `${fence}${name}\n${text}\n${fence}`
}

// 一行最宽取壳的 --app-measure（读者在设置页调它）；没有壳的应用取 33em，与壳的默认值一样宽。
function Prose({ text, streaming }: { text: string; streaming: boolean }) {
  return (
    <Streamdown
      mode={streaming ? 'streaming' : 'static'}
      plugins={plugins}
      controls={controls}
      translations={translations}
      components={components}
      linkSafety={{ enabled: false }}
      codeBlockMaxHeight={0}
      tableMaxHeight={0}
      className="w-full max-w-[var(--app-measure,33em)] text-sm leading-relaxed wrap-anywhere"
    >
      {text}
    </Streamdown>
  )
}

/** 引擎认不得的文法：照原文的等宽文字，角上写着文法的名字。写的人看得到那句声明到了，也看得到缺的是哪个引擎。 */
function Unread({ name, text }: { name: string; text: string }) {
  return (
    <div className="relative w-full max-w-[var(--app-measure,33em)] rounded-md bg-muted">
      <span data-grammar={name} className="absolute top-1.5 right-2 text-sm text-muted-foreground">
        {name}
      </span>
      <pre className="p-3 pr-16 font-mono text-sm leading-relaxed whitespace-pre-wrap wrap-anywhere">{text}</pre>
    </div>
  )
}

export function LanguageValue({ shape, value, inline, mark }: ValueProps<{ name: string }>) {
  const text = String(value ?? '')
  // 一行高的地方（单元格、回执）不折行地排出来，裁与量是那一处的窗的事（shape-value.tsx 的 Peek）：在这里先切成第一行，
  // 窗就量不出藏着东西。看全文在点开的浮层里，那里不是 inline。
  if (inline) return mark.name === ANSI ? <TerminalLine text={text} /> : <span className="whitespace-pre">{text}</span>
  const streaming = shape.kind === 'log'
  const body = mark.name === ANSI ? (
    <Terminal text={text} framed={!streaming} />
  ) : MARKDOWN.has(mark.name) ? (
    <Prose text={text} streaming={streaming} />
  ) : code.supportsLanguage(mark.name as Grammar) ? (
    <Prose text={fenced(mark.name, text)} streaming={streaming} />
  ) : (
    <Unread name={mark.name} text={text} />
  )
  if (!streaming) return body
  return <Following label={shape.title ?? '追加的文字'}>{text === '' ? <Empty /> : body}</Following>
}

function Empty() {
  return <span className="text-sm text-muted-foreground">还没有记录</span>
}
