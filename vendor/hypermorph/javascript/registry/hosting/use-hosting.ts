import type { CommandView, FieldView, Shape } from '@hypermorph/view'
import { useMemo } from 'react'
import { choiceWords } from '../live/shape-value'
import { type Live, useLive } from '../live/use-live'
import type { Flight, HostingState, Landed, Pin } from './types'

/*
 * 一位管家在页面里的样子：useLive 交回的视图模型，按 hypermorph.hosting 的 Hosting 读出状态。
 *
 * 屏幕上的字从描述取（hypermorph 的 docs/explanation/hosting.rst“看板：管家被看见的样子”）：区块名是字段的 Title，
 * 排着的一件是 Intent 形状的 Title，阶段与结局的说法是 Phase 与 Ending 的 ValueTitles，一件里各个成员（阶段、输出、
 * 日志、此刻）的名字是 Flight、Landed、Pin 字段上的 Title。这里只负责从视图模型里把它们找出来，组件里不再写一遍。
 *
 * 状态取自视图模型的字段值，不另开一份观察：设值器在途时字段显示点下的值（pending.ts），看板读到的与面板一致。
 */

/** 看板画的四块：管家状态里的字段名。 */
export type Section = 'flights' | 'queued' | 'recent' | 'pinned'

export interface HostingLive {
  live: Live
  /** 管家此刻的状态；描述或第一份快照还没到时为 null。子类声明的公共配置也在其中，只是不在这个类型里。 */
  state: HostingState | null
  /** 管家的一个字段；描述还没到时为 undefined。 */
  field(name: Section): FieldView | undefined
  /** 管家的一条命令；描述还没到时为 undefined。 */
  command(name: string): CommandView | undefined
  /** 排着的一件的形状（``queued`` 里一组的成员）：它的标题是排着的一件的说法。 */
  intent: Shape | undefined
  /** 一次飞行里一个成员的形状（``flights`` 的值）。 */
  flight(member: keyof Flight): Shape | undefined
  /** 落了地的一件里一个成员的形状（``recent`` 的成员）。 */
  landed(member: keyof Landed): Shape | undefined
  /** 钉着的一组里一个成员的形状（``pinned`` 的值）。 */
  pin(member: keyof Pin): Shape | undefined
}

export function useHosting(objectId: string | null, options?: { paused?: boolean }): HostingLive {
  const live = useLive(objectId, options)
  // useLive 每次渲染交回一个新对象；按它实际会变的几项记忆，看板与 useTask 拿到的句柄只在这些变了时才换。
  return useMemo(() => hostingOf(live), [live.objectId, live.view, live.status, live.version, live.life, live.invoke])
}

/** 从一个活对象的样子读出管家：useHosting 的正文，测试与自己持有 Live 的应用也可以直接用。 */
export function hostingOf(live: Live): HostingLive {
  const view = live.view
  const fields = new Map(view?.fields.map((field) => [field.name, field]))
  const commands = new Map(view?.commands.map((command) => [command.name, command]))
  const entry = (name: Section) => entryOf(fields.get(name)?.shape)
  const state = view === null ? null : (Object.fromEntries(view.fields.map((field) => [field.name, field.value])) as unknown as HostingState)
  return {
    live,
    state,
    field: (name) => fields.get(name),
    command: (name) => commands.get(name),
    intent: entryOf(entry('queued')),
    flight: (member) => memberOf(entry('flights'), member),
    landed: (member) => memberOf(entry('recent'), member),
    pin: (member) => memberOf(entry('pinned'), member),
  }
}

/** 映射的值、集合的成员、可空的取值：一张表里“一行”的形状。 */
function entryOf(shape: Shape | undefined): Shape | undefined {
  switch (shape?.kind) {
    case 'mapping':
      return shape.values
    case 'collection':
      return shape.items
    case 'optional':
      return entryOf(shape.inner)
    default:
      return shape
  }
}

function memberOf(shape: Shape | undefined, name: string): Shape | undefined {
  return shape?.kind === 'record' ? shape.fields.find((field) => field.name === name)?.shape : undefined
}

/** 一个成员给人读的名字：声明处的标题，没说时是它的标识符（默认的品味“不知道的不猜”）。 */
export function titleOf(shape: Shape | undefined, name: string): string {
  return shape?.title ?? name
}

/** 一个取值的说法：有 ValueTitles 时写标题，没有时写取值本身。 */
export function said(shape: Shape | undefined, value: string): string {
  return (shape === undefined ? undefined : choiceWords(shape, value).title) ?? value
}
