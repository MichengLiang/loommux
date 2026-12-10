import type { CommandView, FieldView, ObjectView, Shape } from '@hypermorph/view'
import { hostingOf, type HostingLive } from '../hosting/use-hosting'
import type { HostingState } from '../hosting/types'
import type { Live, Outcome } from '../live/use-live'

/*
 * 托管看板测试用的管家视图：照 hypermorph.hosting.Hosting 的描述经 @hypermorph/view 解析出的形状手写（字段与成员的标题、
 * Phase 与 Ending 的 ValueTitles、streams 的值是 log、log 是一列文字、now 是 unknown、cancel 撤不回来），只留看板读的那几项。
 */

const text: Shape = { kind: 'text', marks: [] }
const titles = (values: Record<string, string>) => [{ mark: 'ValueTitles', values }]
const phase: Shape = { kind: 'choice', values: ['flying', 'cancelling'], source: null, name: 'Phase', title: '阶段', marks: titles({ flying: '飞行中', cancelling: '取消中' }) } as Shape
const ending: Shape = {
  kind: 'choice',
  values: ['completed', 'failed', 'cancelled', 'interrupted'],
  source: null,
  name: 'Ending',
  title: '结局',
  marks: titles({ completed: '完成', failed: '失败', cancelled: '已取消', interrupted: '中断' }),
} as Shape
const record = (fields: Record<string, Shape>): Shape => ({
  kind: 'record',
  marks: [],
  fields: Object.entries(fields).map(([name, shape]) => ({ name, required: true, shape })),
})
const flight = record({
  group: { ...text, title: '组' },
  phase,
  streams: { kind: 'mapping', keys: text, values: { kind: 'log', marks: [] }, marks: [], title: '输出' },
  log: { kind: 'collection', items: text, marks: [], title: '日志' },
  now: { kind: 'unknown', schema: {}, marks: [], title: '此刻' },
})
const landed = record({ id: { ...text, title: '任务' }, ending, excerpt: { ...text, title: '末尾' }, error: { ...text, title: '错误' } })
const pin = record({ by: { ...text, title: '谁钉的' }, at: { kind: 'time', marks: [], title: '钉上的时刻' }, items: { kind: 'collection', items: landed, marks: [] } })
const intent: Shape = { ...record({ id: { ...text, title: '任务' } }), title: '排着' }

const field = (name: string, title: string, shape: Shape, value: unknown): FieldView =>
  ({ name, title, description: null, updateMode: 'mapping', shape, kept: null, resident: null, value, modifiedBy: [], setter: null }) as FieldView
const command = (name: string, description: string, extra: Partial<CommandView> = {}): CommandView =>
  ({
    name,
    description,
    explanation: null,
    returns: null,
    raises: [],
    irreversible: false,
    modifies: null,
    result: { kind: 'unknown', schema: null, marks: [] },
    parameters: [],
    caller: null,
    sets: null,
    kind: 'form',
    available: true,
    unavailable: null,
    ...extra,
  }) as CommandView

export const EMPTY: HostingState = { concurrency: 4, version: 1, secrets: {}, queued: {}, flights: {}, recent: [], pinned: {} }

export function hostingView(state: HostingState): ObjectView {
  return {
    objectId: 'steward',
    name: 'Hosting',
    description: null,
    version: 1,
    fields: [
      field('concurrency', '并发上限', { kind: 'number', integer: true, marks: [] } as Shape, state.concurrency),
      field('queued', '排着的组', { kind: 'mapping', keys: text, values: { kind: 'collection', items: intent, marks: [] }, marks: [] }, state.queued),
      field('flights', '在飞的', { kind: 'mapping', keys: text, values: flight, marks: [] }, state.flights),
      field('recent', '刚落地的', { kind: 'collection', items: landed, marks: [] }, state.recent),
      field('pinned', '钉着的', { kind: 'mapping', keys: text, values: pin, marks: [] }, state.pinned),
    ],
    commands: [
      command('start', '开跑一组。'),
      command('cancel', '取消一件。', { irreversible: true }),
      command('detail', '取一件的全部：参数、结局、各条输出的全文、日志与最后一版此刻。'),
      command('unpin', '把钉着的一组取下。'),
    ],
  } as unknown as ObjectView
}

export function hostingLive(state: HostingState | null, invoke: Live['invoke'] = async (): Promise<Outcome> => ({ ok: true, value: null })): HostingLive {
  return hostingOf({ objectId: 'steward', view: state === null ? null : hostingView(state), status: 'live', version: 1, life: null, invoke })
}
