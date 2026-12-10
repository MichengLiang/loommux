import test from 'node:test'
import assert from 'node:assert/strict'
import type { Shape } from '@hypermorph/view'
import { renderToStaticMarkup } from 'react-dom/server'
import { Value } from '../live/matching'

/*
 * 标了文法的文字与追加的文字（docs/explanation/matching/defaults.rst）：markdown 照它排版，高亮引擎认得的文法照它高亮，
 * 认不得的照实显示；追加的文字是一块能拿到键盘焦点的滚动区。跟不跟到底取决于读者滚到了哪里，那要真实的浏览器量，
 * 这里看的是画了什么。
 */

const grammar = (name: string, kind: 'text' | 'log' = 'text', extra: Partial<Shape> = {}) =>
  ({ kind, marks: [{ mark: 'Language', name }], ...extra }) as Shape
const html = (shape: Shape, value: unknown, inline = false) => renderToStaticMarkup(<Value shape={shape} value={value} inline={inline} />)

test('markdown 照它排版：标题、列表是元素，不是一行行原文；标题收在正文附近的字号', () => {
  const page = html(grammar('markdown'), '# 标题\n\n- 一项\n- 两项\n\n一句**强调**。')
  assert.match(page, /<h1[^>]*class="[^"]*text-lg[^"]*"[^>]*>标题<\/h1>/)
  assert.match(page, /<li[^>]*>[^<]*一项/)
  assert.match(page, /data-streamdown=\"strong\">强调</)
  assert.doesNotMatch(page, /# 标题/)
})

test('高亮引擎认得的文法交给同一个引擎画成代码块，没有那个没人认领的小块', () => {
  const page = html(grammar('python'), 'print(1)')
  assert.match(page, /data-streamdown="code-block/)
  assert.match(page, /data-language="python"/)
  assert.doesNotMatch(page, /data-mark="Language"/)
})

test('正文里的反引号不会提前合上围栏', () => {
  const page = html(grammar('python'), 'text = """\n```\n"""')
  assert.match(page, /data-language="python"/)
  assert.match(page, /```/)
})

test('认不得的文法照实显示：等宽的原文，角上写着文法的名字', () => {
  const page = html(grammar('klingon'), 'nuqneH\n  Qapla')
  assert.match(page, /data-grammar="klingon"[^>]*>klingon</)
  assert.match(page, /<pre[^>]*font-mono[^>]*>nuqneH\n {2}Qapla<\/pre>/)
})

test('一行高的地方不折行地排出全文，裁与量交给那一处的窗', () => {
  assert.equal(html(grammar('markdown'), '第一行\n第二行', true), '<span class="whitespace-pre">第一行\n第二行</span>')
})

test('追加的文字是一块能拿到键盘焦点的区域，名字是它的标题；标了文法的追加文字也是', () => {
  const plain = html({ kind: 'log', title: '日志', marks: [] } as Shape, '开始\n浇水')
  assert.match(plain, /role="region"/)
  assert.match(plain, /tabindex="0"/)
  assert.match(plain, /aria-label="日志"/)
  // 设计过的滚动区要声明出来，版面检查（只在设计过的地方滚动）据此放行它。
  assert.match(plain, /data-scroll-region/)
  const spoken = html(grammar('markdown', 'log', { title: '它说过的话' }), '**好**')
  assert.match(spoken, /aria-label="它说过的话"[^>]*>/)
  assert.match(spoken, /data-streamdown=\"strong\">好</)
  assert.match(html({ kind: 'log', marks: [] } as Shape, ''), /aria-label="追加的文字"[\s\S]*还没有记录/)
})

test('没有标题的追加文字照实没有名字可取，区域写“追加的文字”', () => {
  assert.match(html(grammar('markdown', 'log'), ''), /aria-label="追加的文字"[\s\S]*还没有记录/)
})
