import test from 'node:test'
import assert from 'node:assert/strict'
import type { Shape } from '@hypermorph/view'
import type { Line } from '../live/ansi'
import { renderToStaticMarkup } from 'react-dom/server'
import { ansiGroups, ansiReader, isBlank, look, parseAnsi } from '../live/ansi'
import { Value } from '../live/matching'

/*
 * 终端输出（docs/explanation/matching/defaults.rst 的“终端输出”）：标了 ansi 的文字照程序自己的颜色画。前一半看解析
 * （样式、其余转义、没到齐的转义、回车），后一半看三处的画法（占满整行、追加的文字、一行高的地方）。颜色真画成什么、
 * 跨行接不接得上、单元格里放不放得下，在检查器的 e2e 里量。
 */

const plain = (text: string) => parseAnsi(text).map((line) => line.map((run) => run.text).join('')).join('\n')
const runs = (text: string) => parseAnsi(text).map((line) => line.map((run) => [run.text, run.style]))

test('基本的 SGR', () => {
  assert.deepEqual(runs('\x1b[31mFAIL\x1b[0m ok \x1b[1;32mgreen\x1b[0m'), [[['FAIL', { fg: 1 }], [' ok ', {}], ['green', { bold: true, fg: 2 }]]])
})
test('256 色与真彩色，冒号与分号两种写法', () => {
  assert.deepEqual(runs('\x1b[38;5;208mo\x1b[48;5;21mb\x1b[0m')[0], [['o', { fg: [255, 135, 0] }], ['b', { fg: [255, 135, 0], bg: [0, 0, 255] }]])
  assert.deepEqual(runs('\x1b[38;5;9mx\x1b[38;2;10;200;30my\x1b[38:2::1:2:3mz\x1b[38:2:4:5:6mw\x1b[38:5:2mv')[0].map(([t, s]) => [t, (s as any).fg]), [['x', 9], ['y', [10, 200, 30]], ['z', [1, 2, 3]], ['w', [4, 5, 6]], ['v', 2]])
})
test('其余转义不露字面，也不吞文字', () => {
  assert.equal(plain('a\x1b[2Kb\x1b[1Ac\x1b[?25ld\x1b[0Ke\x1b[3;4Hf'), 'abcdef')
  assert.equal(plain('x\x1b]0;title\x07y \x1b]8;;https://e.com\x1b\\link\x1b]8;;\x1b\\ z'), 'xy link z')
  assert.equal(plain('line1\x1b[2K\nline2 has no emm'), 'line1\nline2 has no emm')
  assert.equal(plain('a\x1b(Bb\x07c\x08d'), 'abcd')
  assert.deepEqual(runs('a\x1b[2Kb\x1b[31mred')[0], [['ab', {}], ['red', { fg: 1 }]])
})
test('没到齐的转义留到下一次：流的末尾不露字面', () => {
  for (const tail of ['\x1b', '\x1b[', '\x1b[3', '\x1b[38;5;2', '\x1b]0;tit', '\x1b]8;;http://e\x1b']) assert.equal(plain('abc' + tail), 'abc', JSON.stringify(tail))
  assert.equal(plain('abc\x1b[31'), 'abc')
})
test('回车盖掉本行原来的；\\r\\n 与 \\n 是换行', () => {
  assert.equal(plain('10%\r20%\r30%\nnext\r\nwin\n'), '30%\nnext\nwin\n')
  assert.equal(plain('abc\r'), 'abc')
  assert.equal(plain('a\r\x1b[2Kb'), 'b')
})
test('样式跨行延续；相邻同样式的段合并', () => {
  assert.deepEqual(runs('\x1b[31ma\nb\x1b[0m c'), [[['a', { fg: 1 }]], [['b', { fg: 1 }], [' c', {}]]])
  assert.equal(parseAnsi('\x1b[31ma\x1b[31mb')[0].length, 1)
})
test('SGR 的边角：22 同时关粗与淡；空参数是 0；超界与残缺的颜色忽略；4:0 关下划线', () => {
  assert.deepEqual(runs('\x1b[1;2mx\x1b[22my')[0], [['x', { bold: true, dim: true }], ['y', {}]])
  assert.deepEqual(runs('\x1b[31mx\x1b[my\x1b[;31mz')[0], [['x', { fg: 1 }], ['y', {}], ['z', { fg: 1 }]])
  assert.deepEqual(runs('\x1b[38;5;300mx\x1b[38;2;1;2mx')[0], [['xx', {}]])
  assert.deepEqual(runs('\x1b[4mx\x1b[4:0my')[0], [['x', { underline: true }], ['y', {}]])
})
// 跟着长：一段段喂进来，与一次解析全文得出同样的行。切点落在转义中间、\r 与 \n 之间、两个字的代理对中间，都一样。
const STREAMS = [
  '\x1b[1m\x1b[31mFAILED\x1b[0m test_a.py::t - \x1b[33mAssertionError\x1b[0m\n  \x1b[2mdetail\x1b[0m\n',
  '10%\r20%\r\x1b[2K30%\r\nnext\r\nwin\n\x1b[31mred\nstill red\x1b[0m plain',
  'x\x1b]0;title\x07y \x1b]8;;https://e.com\x1b\\link\x1b]8;;\x1b\\ z\x1b(Bq\x07\x08\x1b[38:2::1:2:3m真彩\x1b[38;5;208m橙',
  '中文输出😀\r覆盖😀\n\x1b[1;4m粗下划\x1b[22;24m 普通\r\n末行\x1b[3',
]
const read = (pieces: string[]) => {
  const reader = ansiReader()
  let text = ''
  let lines = reader(text)
  for (const piece of pieces) lines = reader((text += piece))
  return lines
}

test('跟着长：切成两段、三段的每一种切法，都与一次解析全文相同', () => {
  for (const text of STREAMS) {
    const whole = parseAnsi(text)
    for (let i = 0; i <= text.length; i++) {
      assert.deepEqual(read([text.slice(0, i), text.slice(i)]), whole, `${JSON.stringify(text)} @${i}`)
      for (let j = i; j <= text.length; j++) assert.deepEqual(read([text.slice(0, i), text.slice(i, j), text.slice(j)]), whole, `${JSON.stringify(text)} @${i},${j}`)
    }
    assert.deepEqual(read([...text]), whole, `${JSON.stringify(text)} 一个字一个字`)
  }
})

test('跟着长：换过行的行原样交回，正在长的那一行每次是新的一份', () => {
  const reader = ansiReader()
  const first = reader('\x1b[31mone\ntw')
  const second = reader('\x1b[31mone\ntwo\nthr')
  assert.equal(second[0], first[0])
  assert.notEqual(second[1], first[1])
  // 交出去的那一行不被后来的一段改掉：渲染拿着的是它自己的一份。
  assert.deepEqual(first[1], [{ text: 'tw', style: { fg: 1 } }])
  assert.deepEqual(second.map((line) => line.map((run) => run.text).join('')), ['one', 'two', 'thr'])
})

test('跟着长：新的全文不是接在后面时从头解析', () => {
  const reader = ansiReader()
  reader('\x1b[31mabc\ndef\r')
  assert.deepEqual(reader('xyz\nq'), parseAnsi('xyz\nq'))
  assert.deepEqual(reader(''), parseAnsi(''))
  assert.deepEqual(reader('\x1b[32mgreen'), parseAnsi('\x1b[32mgreen'))
})

test('分组：收住的组至少一百行、停在有字的一行上，此后是同一个数组；连起来就是全部的行', () => {
  // 空行落在第一百行、第两百行这些收组的地方，也零星散在别处：组要往后挪到有字的那一行才收住。
  const text = Array.from({ length: 450 }, (_, n) => (n % 50 === 49 || n % 7 === 6 ? '' : `\x1b[3${n % 8}mline ${n}`)).join('\n')
  const reader = ansiReader()
  const groups = ansiGroups()
  let previous: Line[][] = []
  for (let cut = 0; cut <= text.length; cut += 97) {
    const lines = reader(text.slice(0, cut))
    const now = groups(lines)
    assert.deepEqual(now.flat(), lines)
    for (const group of now.slice(0, -1)) {
      assert.ok(group.length >= 100 && group[group.length - 1].length > 0)
    }
    previous.slice(0, -1).forEach((group, index) => assert.equal(now[index], group))
    previous = now
  }
  assert.ok(previous.length >= 4)
  // 从头解析过：组跟着重凑。
  const lines = reader('fresh\nstart')
  assert.deepEqual(groups(lines), [lines])
})

test('只有转义的行是空行', () => {
  assert.equal(parseAnsi('\x1b[0m\n\x1b[1m\x1b[31mFAILED').map(isBlank).join(), 'true,false')
})
test('look：调色板用类名，rgb 用行内样式，反色对调，装饰合在一条 text-decoration-line', () => {
  assert.equal(look({ fg: 1 }).className, 'text-red-700 dark:text-red-300')
  assert.equal(look({ fg: [1, 2, 3] }).style?.color, 'light-dark(oklch(from rgb(1 2 3) min(l, 0.5) c h), oklch(from rgb(1 2 3) max(l, 0.8) c h))')
  assert.deepEqual(look({ fg: [1, 2, 3], bg: [4, 5, 6] }).style, { color: 'rgb(1 2 3)', backgroundColor: 'rgb(4 5 6)' })
  assert.equal(look({ inverse: true }).className, 'text-background bg-foreground')
  assert.equal(look({ inverse: true, fg: 1 }).className, 'text-background bg-red-700 dark:bg-red-300')
  assert.equal(look({ underline: true, strike: true }).style?.textDecorationLine, 'underline line-through')
  assert.deepEqual(look({}), {})
})

const ansi = (kind: 'text' | 'log' = 'text', extra: Partial<Shape> = {}) => ({ kind, marks: [{ mark: 'Language', name: 'ansi' }], ...extra }) as Shape
const html = (shape: Shape, value: unknown, inline = false) => renderToStaticMarkup(<Value shape={shape} value={value} inline={inline} />)
const OUT = '\x1b[1m\x1b[31mFAILED\x1b[0m test_a.py::t - \x1b[33mAssertionError\x1b[0m\n  \x1b[2mdetail\x1b[0m\n'

test('占满整行：转义变成样式，字面的转义与“没人认领”的角标都没有；等宽、自带底色', () => {
  const page = html(ansi(), OUT)
  assert.doesNotMatch(page, /\x1b|\[31m|\[0m/)
  assert.doesNotMatch(page, /data-grammar|data-mark/)
  assert.match(page, /<span class="text-red-700 dark:text-red-300" style="font-weight:600">FAILED<\/span>/)
  assert.match(page, /<pre class="w-full font-mono[^"]* rounded-md bg-muted p-3">/)
})

test('追加的文字：在跟随底部的滚动区里照样画，不再画第二层底色；末尾没到齐的转义不露字面', () => {
  const page = html(ansi('log', { title: '输出' }), 'ok \x1b[3')
  assert.match(page, /role="region"/)
  assert.match(page, /aria-label="输出"/)
  assert.match(page, /ok /)
  assert.doesNotMatch(page, /\[3|\x1b/)
  assert.doesNotMatch(page, /p-3">ok/)
})

test('一行高的地方：从开头那一行有字的排起，带着颜色，不折行；末尾没有字的行不要，裁与量交给窗', () => {
  const line = html(ansi(), '\x1b[0m\n' + OUT, true)
  assert.match(line, /^<span class="whitespace-pre"><span class="text-red-700 dark:text-red-300" style="font-weight:600">FAILED<\/span>/)
  assert.match(line, /detail<\/span><\/span>$/)
  assert.equal(html(ansi(), '\x1b[0m\n', true), '<span class="whitespace-pre"></span>')
})

const record = { kind: 'record', marks: [], fields: [
  { name: 'cell', required: true, shape: { kind: 'number', integer: true, marks: [] } },
  { name: 'out', required: true, shape: ansi() },
] } as unknown as Shape
const table = (rows: unknown[]) => html({ kind: 'collection', items: record, marks: [] } as Shape, rows)

test('表格单元格：一行高的窗里是终端输出自己的一行，带着颜色，没有转义的字面；空的照实空着', () => {
  const many = table([{ cell: 1, out: OUT }])
  assert.match(many, /<span class="block max-h-\[1lh\] truncate"><span class="whitespace-pre"><span class="text-red-700/)
  assert.doesNotMatch(many, /\x1b|\[31m/)
  assert.doesNotMatch(table([{ cell: 3, out: '' }]), /popover/)
})

test('并集里的每一项照它所属的那一支画：终端输出照转义上色，记录画成记录，没有一项摊成 JSON', () => {
  const display = { kind: 'record', name: 'Display', marks: [], fields: [
    { name: 'data', required: true, shape: { kind: 'mapping', keys: { kind: 'text', marks: [] }, values: { kind: 'unknown', schema: {}, marks: [] }, marks: [] } },
  ] }
  const output = { kind: 'collection', marks: [], items: { kind: 'union', marks: [], options: [ansi('log'), display] } } as unknown as Shape
  const page = html(output, ['\x1b[31mred\x1b[0m\n', { data: { 'text/plain': '<Figure size 640x480>' } }])
  assert.match(page, /<span class="text-red-700 dark:text-red-300">red<\/span>/)
  assert.doesNotMatch(page, /\\u001b|\x1b/)
  assert.match(page, /&lt;Figure size 640x480&gt;/)
  assert.doesNotMatch(page, /\{&quot;data&quot;/)
})
