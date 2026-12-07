import { defaultKeymap, history, historyKeymap } from '@codemirror/commands'
import { bracketMatching, HighlightStyle, indentOnInput, indentUnit, LanguageDescription, syntaxHighlighting } from '@codemirror/language'
import { languages } from '@codemirror/language-data'
import { Compartment, EditorState, type Extension, Prec } from '@codemirror/state'
import { EditorView, keymap, placeholder as placeholderText } from '@codemirror/view'
import { tags } from '@lezer/highlight'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { InputGroup } from '@/components/ui/input-group'
import type { InputProps } from './matching'
import { placeholderOf } from './parameter-input'

/*
 * 标了文法的参数怎样填：一块 CodeMirror 6 编辑器（docs/explanation/matching/defaults.rst 的“代码编辑器”）。
 *
 * 文法的名字与看的那一侧是同一个（Language 的 name，围栏代码块的信息串），交给 language-data 精确地认；认不得的照样是
 * 一块有缩进、有撤销的编辑器，角上写着文法的名字，与 grammar.tsx 的 Unread 对称。
 *
 * 编辑区是一块 contenteditable：<label for> 给不了它名字，它照 described 里的 aria-labelledby 得到名字；id 放在编辑区上，
 * 点参数的名字聚焦的是它（parameter-input.tsx 的 ParameterInput）。外框与焦点描边是壳的 InputGroup：编辑区带着
 * data-slot="input-group-control"，聚焦与报错的样子与数字框带单位时相同。
 */

// 与看的那一侧（streamdown 的 shiki，默认 github-light / github-dark）同源的一组颜色。亮暗由 CSS 的 light-dark() 跟着
// color-scheme 切换：壳在根元素与 .dark 上声明了它，编辑器不必观察页面的主题。
const pair = (light: string, dark: string) => `light-dark(${light}, ${dark})`
const github = HighlightStyle.define([
  { tag: [tags.comment, tags.docComment], color: pair('#6a737d', '#8b949e') },
  { tag: [tags.keyword, tags.modifier, tags.operatorKeyword, tags.controlKeyword, tags.definitionKeyword, tags.moduleKeyword], color: pair('#d73a49', '#ff7b72') },
  { tag: [tags.string, tags.special(tags.string), tags.regexp, tags.character], color: pair('#032f62', '#a5d6ff') },
  { tag: [tags.number, tags.bool, tags.null, tags.atom, tags.self, tags.constant(tags.name)], color: pair('#005cc5', '#79c0ff') },
  { tag: [tags.function(tags.variableName), tags.function(tags.propertyName), tags.definition(tags.function(tags.variableName))], color: pair('#6f42c1', '#d2a8ff') },
  { tag: [tags.typeName, tags.className, tags.namespace], color: pair('#6f42c1', '#ffa657') },
  { tag: [tags.propertyName, tags.attributeName, tags.labelName], color: pair('#005cc5', '#79c0ff') },
  { tag: tags.tagName, color: pair('#22863a', '#7ee787') },
  { tag: tags.heading, color: pair('#005cc5', '#79c0ff'), fontWeight: 'bold' },
  { tag: [tags.link, tags.url], color: pair('#032f62', '#a5d6ff'), textDecoration: 'underline' },
  { tag: tags.quote, color: pair('#22863a', '#7ee787') },
  { tag: tags.monospace, color: pair('#005cc5', '#79c0ff') },
  { tag: tags.strong, fontWeight: 'bold' },
  { tag: tags.emphasis, fontStyle: 'italic' },
  { tag: tags.invalid, color: pair('#b31d28', '#ffa198') },
])

// 至少六行高，与多行的输入框相同；长过二十行左右在自己里面滚动。外框由 InputGroup 画，这里只管里面。
const layout = EditorView.theme({
  '&': { color: 'inherit', backgroundColor: 'transparent', maxHeight: '20rem', width: '100%' },
  '&.cm-focused': { outline: 'none' },
  '.cm-scroller': { fontFamily: 'inherit', lineHeight: '1.25rem', overflow: 'auto' },
  '.cm-content': { minHeight: '7.5rem', padding: '0.5rem 0.625rem', caretColor: 'currentColor' },
  '.cm-placeholder': { color: 'var(--muted-foreground)' },
})

/**
 * Ctrl/⌘+Enter 提交编辑器所在的表单。默认键位里它是“在下面插一空行”，所以排在最前；编辑器不在表单里时交回去，照常插行。
 */
const submitForm = Prec.highest(
  keymap.of([
    {
      key: 'Mod-Enter',
      run: (view) => {
        const form = view.dom.closest('form')
        if (form === null) return false
        form.requestSubmit()
        return true
      },
    },
  ]),
)

/**
 * 一个文法的语法支持；认不得时为 null。先按名字与别名精确地认，再把名字当文件扩展名认（围栏名常常就是扩展名：
 * py、rs、yml）。不做模糊匹配：模糊时 text 会被认成 LaTeX。
 */
async function supportFor(name: string): Promise<Extension | null> {
  const found = LanguageDescription.matchLanguageName(languages, name, false) ?? LanguageDescription.matchFilename(languages, `x.${name}`)
  return found === null ? null : found.load()
}

type Described = InputProps['described']

/** 编辑区要带的属性：id 与名字、说明、报错的指向。CodeMirror 自己给了 role="textbox" 与 aria-multiline。 */
function contentAttributes(id: string, required: boolean, described: Described): Extension {
  return EditorView.contentAttributes.of({
    id,
    'data-slot': 'input-group-control',
    'aria-labelledby': described['aria-labelledby'],
    ...(required ? { 'aria-required': 'true' } : {}),
    ...(described['aria-invalid'] ? { 'aria-invalid': 'true' } : {}),
    ...(described['aria-describedby'] ? { 'aria-describedby': described['aria-describedby'] } : {}),
  })
}

const textOf = (value: unknown) => (value === undefined || value === null ? '' : String(value))

export function CodeInput({ id, shape, value, onChange, onBlur, inputRef, required, described, mark }: InputProps<{ name: string }>) {
  const host = useRef<HTMLDivElement>(null)
  const [view, setView] = useState<EditorView | null>(null)
  const [unread, setUnread] = useState(false)
  // 编辑器只建一次，回调却常常换新（表单的钩子每次渲染给新的函数）：编辑器读这里最新的那一份。
  const latest = useRef({ onChange, onBlur })
  useLayoutEffect(() => {
    latest.current = { onChange, onBlur }
  })
  const [attributes] = useState(() => new Compartment())
  const [language] = useState(() => new Compartment())
  const [start] = useState(() => ({ doc: textOf(value), placeholder: placeholderOf(shape), attributes: contentAttributes(id, required, described) }))

  useEffect(() => {
    const editor = new EditorView({
      parent: host.current!,
      state: EditorState.create({
        doc: start.doc,
        extensions: [
          submitForm,
          // 不绑 Tab：编辑器住在一张表单里，Tab 照常走到下一项；缩进由回车、退格与 Ctrl/⌘+]、[ 完成（defaultKeymap）。
          keymap.of([...defaultKeymap, ...historyKeymap]),
          history(),
          indentOnInput(),
          indentUnit.of('    '),
          EditorState.tabSize.of(4),
          bracketMatching(),
          EditorView.lineWrapping,
          syntaxHighlighting(github),
          layout,
          start.placeholder === undefined ? [] : placeholderText(start.placeholder),
          language.of([]),
          attributes.of(start.attributes),
          EditorView.updateListener.of((update) => {
            if (!update.docChanged) return
            const text = update.state.doc.toString()
            // 空的是没给，不是空串（与多行的输入框相同）。
            latest.current.onChange(text === '' ? undefined : text)
          }),
          EditorView.domEventHandlers({ blur: () => void latest.current.onBlur() }),
        ],
      }),
    })
    // 长过二十行时滚的是这一层：声明它是设计过的滚动区（版面检查据此放行）。
    editor.scrollDOM.setAttribute('data-scroll-region', '')
    setView(editor)
    return () => {
      editor.destroy()
      setView(null)
    }
  }, [attributes, language, start])

  // 表单的钩子拿它聚焦报错的那一项。
  useEffect(() => {
    if (view === null) return
    inputRef(view.contentDOM)
    return () => inputRef(null)
  }, [view, inputRef])

  // 外面改了值（表单重置、提交以后清空）就换进编辑器；自己敲出来的值回来时与文档相同，什么都不做。
  useEffect(() => {
    if (view === null) return
    const text = textOf(value)
    if (view.state.doc.toString() !== text) view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text } })
  }, [view, value])

  const invalid = described['aria-invalid']
  const describedBy = described['aria-describedby']
  const labelledBy = described['aria-labelledby']
  useEffect(() => {
    view?.dispatch({ effects: attributes.reconfigure(contentAttributes(id, required, { 'aria-invalid': invalid, 'aria-describedby': describedBy, 'aria-labelledby': labelledBy })) })
  }, [view, attributes, id, required, invalid, describedBy, labelledBy])

  // 语法按文法的名字按需加载：每种语言是自己的一小块，第一次用到才取。
  useEffect(() => {
    if (view === null) return
    let current = true
    setUnread(false)
    supportFor(mark.name).then(
      (support) => {
        if (!current) return
        if (support === null) setUnread(true)
        else view.dispatch({ effects: language.reconfigure(support) })
      },
      () => current && setUnread(true),
    )
    return () => {
      current = false
    }
  }, [view, language, mark.name])

  return (
    <InputGroup className="h-auto items-stretch">
      <div ref={host} data-code-input={mark.name} className="flex min-w-0 flex-1 font-mono text-sm" />
      {unread && (
        <span data-grammar={mark.name} className="pointer-events-none absolute top-1.5 right-2 text-sm text-muted-foreground">
          {mark.name}
        </span>
      )}
    </InputGroup>
  )
}
