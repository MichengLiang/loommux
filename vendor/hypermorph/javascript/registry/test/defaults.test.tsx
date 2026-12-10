import test from 'node:test'
import assert from 'node:assert/strict'
import type { FieldView, Shape } from '@hypermorph/view'
import { renderToStaticMarkup } from 'react-dom/server'
import { LiveObjectView } from '../live/live-object-view'
import { defaultMatching, type Matching, MatchingProvider, Value, type ValueProps } from '../live/matching'
import { isLong, linkHref, parseDuration } from '../live/shape-value'

/*
 * 默认的看（docs/explanation/matching/defaults.rst）：已知的画好，不知道的不猜，没人认领的照实显示。
 * 原子是 test/ui.tsx 的替身，这里看的是画了什么字、走了哪一个件，不是原子的样子。
 */

const text = (extra: Partial<Shape> = {}) => ({ kind: 'text', marks: [], ...extra }) as Shape
const number = (extra: Partial<Shape> = {}) => ({ kind: 'number', integer: false, marks: [], ...extra }) as Shape
const task: Shape = {
  kind: 'record',
  name: 'Task',
  marks: [],
  fields: [
    { name: 'title', required: true, shape: text({ title: '要办什么' }) },
    { name: 'why', required: true, shape: text({ format: 'multiline' }) },
    {
      name: 'status',
      required: true,
      shape: { kind: 'choice', values: ['todo', 'done'], source: null, marks: [{ mark: 'ValueTitles', values: { todo: '待办', done: '已办' } }] },
    },
  ],
}
const html = (shape: Shape, value: unknown, options: { inline?: boolean; matching?: Matching } = {}) => {
  const node = <Value shape={shape} value={value} inline={options.inline} />
  return renderToStaticMarkup(options.matching ? <MatchingProvider value={options.matching}>{node}</MatchingProvider> : node)
}

test('行有两种：长短由形状就知道，可空的按取值判', () => {
  for (const shape of [{ kind: 'toggle', marks: [] }, number(), text(), { kind: 'time', marks: [] }, { kind: 'file', marks: [] }] as Shape[]) {
    assert.equal(isLong(shape), false, shape.kind)
  }
  for (const shape of [text({ format: 'multiline' }), text({ marks: [{ mark: 'Language', name: 'markdown' }] }), { kind: 'log', marks: [] }, task] as Shape[]) {
    assert.equal(isLong(shape), true, shape.kind)
  }
  assert.equal(isLong({ kind: 'collection', items: number(), marks: [] }), true)
  assert.equal(isLong({ kind: 'optional', inner: task, marks: [] }), true)
  assert.equal(isLong({ kind: 'optional', inner: number(), marks: [] }), false)
})

test('真假是两种记号，不写开关', () => {
  assert.match(html({ kind: 'toggle', marks: [] }, true), /aria-label="真"/)
  assert.match(html({ kind: 'toggle', marks: [] }, false), /aria-label="假"/)
  assert.doesNotMatch(html({ kind: 'toggle', marks: [] }, true), /开|关/)
  // 假是 ✕，不是短横：短横是“没有值”的记号。
  assert.match(html({ kind: 'toggle', marks: [] }, false), /lucide-x/)
  assert.doesNotMatch(html({ kind: 'toggle', marks: [] }, false), /—|lucide-minus/)
})

test('取值有标题时写标题，原来的取值在悬停处；没有标题写取值本身', () => {
  const choice = task.kind === 'record' ? task.fields[2].shape : task
  const titled = html(choice, 'done', { inline: true })
  assert.match(titled, /已办/)
  assert.match(titled, /data-ui="tooltip-content">done</)
  assert.equal(html({ kind: 'choice', values: ['a'], source: null, marks: [] }, 'a'), '<span class="wrap-anywhere">a</span>')
})

test('取值的解释：短值行放在悬停处，整行的地方写在旁边', () => {
  const choice: Shape = { kind: 'choice', values: ['away'], source: null, marks: [{ mark: 'ValueDescriptions', values: { away: '出门期间多浇一些' } }] }
  assert.match(html(choice, 'away', { inline: true }), /tooltip-content">出门期间多浇一些</)
  assert.match(html(choice, 'away', { inline: false }), /text-muted-foreground">出门期间多浇一些</)
})

test('数后面紧跟单位；没有单位就是光秃秃的数', () => {
  assert.match(html(number({ marks: [{ mark: 'Unit', unit: '°C' }] }), 22.6), /22\.6 °C/)
  assert.equal(html(number(), 22.6), '<span class="tabular-nums wrap-anywhere">22.6</span>')
})

test('两端有界的数画出位置，位置条不是进度条', () => {
  const markup = html({ kind: 'range', integer: true, minimum: 0, maximum: 100, marks: [{ mark: 'Unit', unit: '%' }] } as Shape, 40)
  assert.match(markup, /40 %/)
  assert.match(markup, /width:40%/)
  assert.doesNotMatch(markup, /progress/)
})

test('时刻照读者的语言写，原文在悬停处；日子按 UTC 写，不会变成前一天', () => {
  const time = html({ kind: 'time', marks: [] }, '2026-11-14T00:30:00+08:00')
  assert.match(time, /<time dateTime="2026-11-14T00:30:00\+08:00"/)
  assert.match(time, /tooltip-content">2026-11-14T00:30:00\+08:00</)
  const day = html({ kind: 'date', marks: [] }, '2026-11-14')
  assert.match(day, new RegExp(new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date('2026-11-14T00:00:00Z'))))
  assert.match(html({ kind: 'time', marks: [] }, 'not a time'), />not a time</)
})

test('日期与时间照页面声明的语言写，不跟运行环境', () => {
  // 服务端渲染没有页面：这里替一个只有 <html lang> 的页面。
  const page = globalThis as { document?: unknown }
  try {
    page.document = { documentElement: { lang: 'zh-CN' } }
    assert.match(html({ kind: 'time', marks: [] }, '2026-11-14T00:30:00+08:00'), /2026年11月1[34]日/)
    assert.match(html({ kind: 'date', marks: [] }, '2026-11-14'), />2026年11月14日</)
    // 时刻写到秒：同一分钟里的几件事分得出先后。时区随运行环境，只看秒，不看时与分。
    assert.match(html({ kind: 'time', marks: [] }, '2026-11-14T00:30:05+08:00'), /\d:\d\d:05</)
    page.document = { documentElement: { lang: 'en-US' } }
    assert.match(html({ kind: 'date', marks: [] }, '2026-11-14'), />Nov 14, 2026</)
    assert.match(html({ kind: 'time', marks: [] }, '2026-11-14T00:30:05+08:00'), /\d:\d\d:05\s?[AP]M</)
  } finally {
    delete page.document
  }
})

test('同源的链接带上这一页的署名，别的源与已写了署名的不动；空字符串也是署名，没有署名不带', () => {
  const page = 'http://127.0.0.1:8000/?caller=%E5%B0%8F%E4%BA%AE#/objects?open=desk'
  const via = 'via/%E5%B0%8F%E4%BA%AE%2F%E5%B7%A5%E4%BD%9C%E5%8F%B0/'
  assert.equal(linkHref(via, page, '小亮'), 'http://127.0.0.1:8000/via/%E5%B0%8F%E4%BA%AE%2F%E5%B7%A5%E4%BD%9C%E5%8F%B0/?caller=%E5%B0%8F%E4%BA%AE')
  assert.equal(linkHref('http://127.0.0.1:8000/a?x=1#/objects', page, '小亮'), 'http://127.0.0.1:8000/a?x=1&caller=%E5%B0%8F%E4%BA%AE#/objects')
  assert.equal(linkHref(via, page, ''), 'http://127.0.0.1:8000/via/%E5%B0%8F%E4%BA%AE%2F%E5%B7%A5%E4%BD%9C%E5%8F%B0/?caller=')
  assert.equal(linkHref('http://127.0.0.1:9000/x', page, '小亮'), 'http://127.0.0.1:9000/x')
  assert.equal(linkHref('via/a/?caller=%E5%B0%8F%E5%BC%A0', page, '小亮'), 'via/a/?caller=%E5%B0%8F%E5%BC%A0')
  assert.equal(linkHref(via, page, null), via)
  assert.equal(linkHref(via, undefined, '小亮'), null)
  assert.equal(linkHref('mailto:a@b.c', page, '小亮'), 'mailto:a@b.c')
  assert.equal(linkHref('javascript:alert(1)', page, '小亮'), null)
})

test('链接上给人读的字是解码过的地址，保留字符不解码，href 照原文', () => {
  const shown = html({ kind: 'link', marks: [] } as Shape, 'https://example.com/via/%E5%B0%8F%E4%BA%AE%2F%E5%B7%A5%E4%BD%9C%E5%8F%B0/')
  assert.match(shown, /href="https:\/\/example.com\/via\/%E5%B0%8F%E4%BA%AE%2F%E5%B7%A5%E4%BD%9C%E5%8F%B0\/"/)
  assert.match(shown, />https:\/\/example.com\/via\/小亮%2F工作台\/</)
  assert.match(html({ kind: 'link', marks: [] } as Shape, 'via/%E5%B0%8F'), />via\/小</)
})

test('没声明多行的文字照原样：换行与空格都留着', () => {
  // 标记里的空格总在，并不并掉看的是 CSS：pre-wrap 留着连续的空格，pre-line 会把行首的缩进并掉
  // （浏览器里的断言在检查器的 e2e：单元格里的文字照实分行、留着空格）。
  assert.equal(html(text(), '买了两袋\n顺便买了缓释肥', { inline: true }), '<span class="whitespace-pre-wrap wrap-anywhere">买了两袋\n顺便买了缓释肥</span>')
  assert.equal(html(text(), '换好了：\n    底下垫了一层陶粒', { inline: true }), '<span class="whitespace-pre-wrap wrap-anywhere">换好了：\n    底下垫了一层陶粒</span>')
})

test('时长解析 ISO 8601，解析不出照原文', () => {
  assert.deepEqual(parseDuration('PT1H5M3S'), { hours: 1, minutes: 5, seconds: 3 })
  assert.deepEqual(parseDuration('P1DT2H'), { days: 1, hours: 2 })
  assert.deepEqual(parseDuration('-PT0.5S'), { seconds: -0.5 })
  assert.equal(parseDuration('P'), null)
  assert.equal(parseDuration('一小时'), null)
  assert.match(html({ kind: 'duration', marks: [] }, 'PT1H5M'), /tooltip-content">PT1H5M</)
})

test('能打开的地址是链接，别的协议照原文', () => {
  assert.match(html({ kind: 'link', marks: [] }, 'https://example.com/a'), /<a href="https:\/\/example.com\/a" target="_blank" rel="noreferrer"/)
  assert.doesNotMatch(html({ kind: 'link', marks: [] }, 'javascript:alert(1)'), /<a /)
})

test('相对的地址以页面的地址为基准：有页面时是链接，href 写原文；没有页面时照原文', () => {
  const link = { kind: 'link', marks: [] } as Shape
  assert.doesNotMatch(html(link, 'via/%E5%B0%8F%E4%BA%AE/'), /<a /)
  const page = globalThis as { document?: unknown }
  page.document = { baseURI: 'http://127.0.0.1:8000/?caller=%E5%B0%8F%E4%BA%AE' }
  try {
    assert.match(html(link, 'via/%E5%B0%8F%E4%BA%AE/'), /<a href="via\/%E5%B0%8F%E4%BA%AE\/" target="_blank" rel="noreferrer"/)
    assert.doesNotMatch(html(link, 'javascript:alert(1)'), /<a /)
  } finally {
    delete page.document
  }
})

test('记录的集合是表格：表头是字段的标题，没有标题就是字段名；映射多一列键', () => {
  const list = html({ kind: 'collection', items: task, marks: [] }, [{ title: '买菜', why: '冰箱空了\n顺便买水果', status: 'todo' }])
  assert.match(list, /data-ui="table-head">要办什么</)
  // 表格在自己声明过的滚动区里，放不下时在那里横向滚动；放得下时（服务端渲染量不到，按放得下）不多一个 Tab 停顿。
  assert.match(list, /<div data-scroll-region="true" class="[^"]*overflow-x-auto[^"]*"><span data-ui="table">/)
  assert.doesNotMatch(list, /tabindex|role="region"/i)
  assert.match(list, /data-ui="table-head">why</)
  assert.match(list, /待办/)
  // 单元格是一扇窗：长值经它的件排成一行，放进一行高的窗；短值放进三行高的窗。放不放得下要在浏览器里量（服务端渲染
  // 量不到，按放得下画，不是按钮）；浏览器里的断言在检查器的 e2e：“单元格是一扇窗……”。
  assert.match(list, /<span class="block max-h-\[1lh\] truncate"><span class="whitespace-pre">冰箱空了\n顺便买水果<\/span><\/span>/)
  assert.match(list, /<span class="line-clamp-3 max-h-\[3lh\]"><span class="whitespace-pre-wrap wrap-anywhere">买菜<\/span><\/span>/)
  // 空的文字照实是空的，不是一个点开什么都没有的按钮。
  assert.doesNotMatch(html({ kind: 'collection', items: task, marks: [] }, [{ title: 'a', why: '', status: 'todo' }]), /popover/)
  // 放得下的单行文字照常画，不是触发器（截断要在浏览器里量，服务端渲染量不到，按放得下画）。
  assert.doesNotMatch(html({ kind: 'collection', items: task, marks: [] }, [{ title: 'a', why: '根从底下钻出来了', status: 'todo' }]), /popover/)
  const mapping = html({ kind: 'mapping', keys: text(), values: task, marks: [] }, { '1': { title: '买菜', why: '', status: 'done' } })
  assert.match(mapping, /table-head">键<\/span><span data-ui="table-head">要办什么</)
  // 键也是值：键上说过标题时，键那一列的表头就是它。
  const named = html({ kind: 'mapping', keys: text({ name: 'TaskId', title: '编号' }), values: task, marks: [] }, { '1': { title: '买菜', why: '', status: 'done' } })
  assert.match(named, /table-head">编号<\/span><span data-ui="table-head">要办什么</)
})

test('单元格里的集合写“N 项”、总是点得开；空的集合照实写“无”，不是按钮', () => {
  const tagged: Shape = { kind: 'record', marks: [], fields: [{ name: 'tags', required: true, shape: { kind: 'collection', items: text(), marks: [] } as Shape }] } as Shape
  const rows = (tags: string[]) => html({ kind: 'collection', items: tagged, marks: [] }, [{ tags }])
  assert.match(rows(['绿萝', '耐阴']), /popover-trigger"><span class="block max-h-\[1lh\] truncate"><span>2 项<\/span><\/span>/)
  assert.doesNotMatch(rows([]), /popover/)
  assert.match(rows([]), /text-muted-foreground">无</)
})

test('点了名的记录不拆成表格：列表里、映射里都交给那个件', () => {
  const Named = ({ value }: ValueProps) => <b data-by="Task">{(value as { title: string }).title}</b>
  const matching = { ...defaultMatching, values: { ...defaultMatching.values, Task: Named } }
  const list = html({ kind: 'collection', items: task, marks: [] }, [{ title: '买菜' }, { title: '洗衣' }], { matching })
  assert.doesNotMatch(list, /data-ui="table"/)
  assert.match(list, /<b data-by="Task">买菜<\/b><b data-by="Task">洗衣<\/b>/)
  assert.doesNotMatch(html({ kind: 'mapping', keys: text(), values: task, marks: [] }, { a: { title: '买菜' } }, { matching }), /data-ui="table"/)
})

test('标量的集合是一排小块，空的写“无”', () => {
  assert.match(html({ kind: 'collection', items: text(), marks: [] }, ['a', 'b']), /rounded-md bg-muted[^>]*><span class="whitespace-pre-wrap wrap-anywhere">a<\/span><\/span>/)
  assert.match(html({ kind: 'collection', items: text(), marks: [] }, []), />无</)
})

test('没有值是一个不抢眼的记号', () => {
  assert.match(html({ kind: 'optional', inner: number(), marks: [] }, null), /<span aria-hidden="true">—<\/span><span class="sr-only">没有值<\/span>/)
})

test('没人认领的标记照实显示：值照结构画，后面写着标记带的话', () => {
  const shape = number({ marks: [{ mark: 'Currency', code: 'CNY' }] })
  const markup = html(shape, 3)
  assert.match(markup, /3<\/span>/)
  assert.match(markup, /data-mark="Currency"[^>]*>CNY</)
  assert.match(markup, /tooltip-content">Currency\(code=&quot;CNY&quot;\)</)
  // 表里认领了它，就由那个件画，不再另写。
  const Money = ({ mark }: ValueProps<{ code: string }>) => <b>{mark.code}</b>
  assert.equal(html(shape, 3, { matching: { ...defaultMatching, values: { ...defaultMatching.values, Currency: Money } } }), '<b>CNY</b>')
  // 默认的件自己读的标记不算没人认领。
  assert.doesNotMatch(html(number({ marks: [{ mark: 'Unit', unit: 'ml' }] }), 3), /data-mark/)
})

const field = (extra: Partial<FieldView>): FieldView =>
  ({ name: 'temperature', title: null, description: null, updateMode: 'replace', shape: number(), kept: null, resident: null, modifiedBy: [], setter: null, value: 22.6, ...extra }) as FieldView

const panel = (fields: FieldView[]) =>
  renderToStaticMarkup(
    <LiveObjectView
      live={{ objectId: 'x', status: 'live', view: { objectId: 'x', name: 'X', description: null, version: 1, fields, commands: [] } } as never}
    />,
  )

test('展签是标题，没有标题就是标识符，不从解释里裁名字；解释在悬停处', () => {
  assert.match(panel([field({})]), />temperature</)
  const titled = panel([field({ title: '气温', description: '温室里离地一米处的读数' })])
  assert.match(titled, /tooltip-trigger">气温<\/span><span data-ui="tooltip-content">温室里离地一米处的读数</)
  assert.doesNotMatch(panel([field({ description: '温室里离地一米处的读数' })]), />温室里离地一米处的读数<\/span><\/span><div/)
})

test('长值的行名字在上、值占满整行；短值的行名字在左', () => {
  const markup = panel([field({}), field({ name: 'notes', shape: text({ format: 'multiline' }), value: '一\n二' })])
  assert.match(markup, /data-field="temperature" data-row="short"/)
  assert.match(markup, /data-field="notes" data-row="long"/)
})
