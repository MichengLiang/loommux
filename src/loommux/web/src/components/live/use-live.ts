import type { CommandView, FieldView, ObjectView } from '@hypermorph/view'
import { CommandResultUnknownError, RemoteCommandError, invokeCommand, postCommandResult } from '@hypermorph/state'
import { resolveView } from '@hypermorph/view'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { type Pending, overlay, settled } from './pending'
import type { Violation } from './validation'
import { type ObjectLife, type WatchStatus, useBaseUrl, useCaller, useWatched } from './watching'

/*
 * 一个活对象在页面里的样子：屏幕观察流里它的条目、无头视图模型与命令。
 *
 * 整页一份观察（一条连接），这里在组件挂载期间持有对象、读取条目并交给
 * @hypermorph/view 解析；React 只负责渲染。
 *
 * 设值器点下去，视图里那个字段当场显示点下的值，等观察跟上这次提交再放下（见 pending.ts）。记在这一层而不是
 * 控件里：守卫一翻，控件换了一个元素，控件里的状态就丢了；控件、字段那一行与开发者换上的组件读的都是视图。
 */

export type { ObjectLife, WatchStatus }

/**
 * 一次命令的结果，按钮旁据此显示原因。失败的 ``status`` 是服务端拒绝时的 HTTP 状态；
 * 回答没有到达或命令没有发出时为 0，但这个诊断值不能区分执行事实。
 * ``failure`` 区分远端信封、结果未知与本地拒绝；前两者的 ``error`` 保留 state 层的原始错误，
 * 包括 phase、executed、committed 与公开错误标识。参数违规由表单落到对应字段。
 */
export type Outcome =
  | { ok: true; value: unknown }
  | ({ ok: false; status: number; message: string; violations?: Violation[] } & (
      | { failure: 'remote'; error: RemoteCommandError }
      | { failure: 'unknown'; error: CommandResultUnknownError }
      | { failure: 'local'; error?: unknown }
    ))

export interface Live {
  /** 不在看任何对象时是 null（见 useWatched）。 */
  objectId: string | null
  /** 设值器点下、观察还没跟上时，那个字段的值是点下的值。 */
  view: ObjectView | null
  status: WatchStatus
  /** 页面手里那份状态的版本；暂停期间停在暂停之前。 */
  version: number | null
  /**
   * 页面手里那份状态属于这个身份的哪一生；还没有基线时是 null。同一身份关了又开，它随之改变（见
   * Hypermorph 的 object-lives）：要只看一个对象的人，拿它与自己最初看到的那一生比。
   */
  life: ObjectLife | null
  /** 设值器走完整提交（``POST /commands/result``\ ），要它带回的版本判断观察跟上了没有；其余命令只取业务值。 */
  invoke(command: CommandView, values?: Record<string, unknown>): Promise<Outcome>
}

let nextPending = 0

/** objectId 为 null 时不持有：视图是 null，状态是 unwatched，没有命令可以调用。 */
export function useLive(objectId: string | null, { paused = false }: { paused?: boolean } = {}): Live {
  const { descriptor, snapshot, status, life } = useWatched(objectId, paused)
  const caller = useCaller()
  const baseUrl = useBaseUrl()
  const version = snapshot?.version ?? null
  const [pending, setPending] = useState<readonly Pending[]>([])
  // 每次渲染都从观察到的与还没落定的一起推出显示什么：回声到达的那一次渲染里设定同时放下，没有只看到旧值的一帧。
  const open = useMemo(
    () => pending.filter((item) => item.objectId === objectId && !settled(item, { version, life, status })),
    [pending, objectId, version, life, status],
  )
  // 清理在最新的表上筛：拿渲染时算好的 open 整个换掉，会丢掉渲染与这个 effect 之间刚点下的那一项，控件点了
  // 仍显示旧值（实测约每千次一次）。放下是单调的，筛掉的不会是新点下的那一项。
  // 只在渲染时算出确有项目落定时才清理。updater 交回同一份表也不是没有代价：这个组件上已经排着观察的下一帧时，
  // React 不能提前判定“没变”，只能再排一次渲染；整页一份观察，每帧叫醒所有持有者，帧比渲染来得快时，每帧多出的
  // 这一次让嵌套更新的计数一路累加，越过上限就是 React #185（seekcrowd#010）。
  const anySettled = open.length !== pending.length
  useEffect(() => {
    if (!anySettled) return
    setPending((current) => {
      const keep = current.filter((item) => item.objectId === objectId && !settled(item, { version, life, status }))
      return keep.length === current.length ? current : keep
    })
  }, [anySettled, pending, objectId, version, life, status])
  const view = useMemo(
    () => (descriptor && snapshot ? overlay(resolveView(descriptor, snapshot), open) : null),
    [descriptor, snapshot, open],
  )

  const invoke = useCallback(
    async (command: CommandView, values: Record<string, unknown> = {}): Promise<Outcome> => {
      if (objectId === null) return { ok: false, failure: 'local', status: 0, message: NOT_WATCHING }
      const parameter = command.parameters[0]
      // 设值器的效果是它自己陈述的，在这一次点击里就记下，同一次渲染看到。
      const mine: Pending | null =
        command.sets !== null && parameter !== undefined && values[parameter.name] !== undefined
          ? { id: nextPending++, objectId, field: command.sets, value: values[parameter.name] as FieldView['value'], life, version: null }
          : null
      if (mine !== null) setPending((current) => [...current, mine])
      try {
        if (mine === null) {
          const result = await invokeCommand(objectId, command.name, values, { caller, baseUrl })
          return { ok: true, value: result.value }
        }
        // 关联一次操作与它的版本，用完整提交（Hypermorph 的 design-command-results）；设值器是人手点的，不是最常走的路。
        const result = await postCommandResult({ objectId, name: command.name, values }, { caller, baseUrl })
        setPending((current) => current.map((item) => (item.id === mine.id ? { ...item, version: result.snapshot.version } : item)))
        return { ok: true, value: result.value }
      } catch (error) {
        // 被拒当场放下，控件回到观察到的值；结果未知也放下：撑着就再没有放下的条件，会一直显示一个不知道成没成的值。
        if (mine !== null) setPending((current) => current.filter((item) => item.id !== mine.id))
        return commandFailure(error)
      }
    },
    [objectId, caller, baseUrl, life],
  )

  return { objectId, view, status, version, life, invoke }
}

const NOT_WATCHING = '没有在看任何对象，没有命令可以调用'
const UNKNOWN = '没有收到命令的回答，不知道它执行了没有'

/** 自定义命令适配与 useLive 共用的失败转换；保留 state 层已经判定的执行事实。 */
export function commandFailure(error: unknown): Extract<Outcome, { ok: false }> {
  // 信封里的 message 是领域或 Runtime 给出的原因，例如守卫的那句话。
  if (error instanceof RemoteCommandError) {
    const violations = error.data.violations
    const status = error.diagnostics.status
    return Array.isArray(violations) && violations.length > 0
      ? { ok: false, failure: 'remote', error, status, message: error.message, violations: violations as Violation[] }
      : { ok: false, failure: 'remote', error, status, message: error.message }
  }
  if (error instanceof CommandResultUnknownError) return { ok: false, failure: 'unknown', error, status: 0, message: UNKNOWN }
  // 参数在发出之前被拒：不是 JSON 值。参数表里没有的名字由服务端以 400 拒绝，走上面那一支。
  return { ok: false, failure: 'local', error, status: 0, message: error instanceof Error ? error.message : String(error) }
}
