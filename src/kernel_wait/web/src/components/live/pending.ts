import type { FieldView, ObjectView } from '@hypermorph/view'
import { type ObjectLife, type WatchStatus, sameLife } from '@hypermorph/state'

/*
 * 设值器点下去、回声还没到的那段时间，页面显示什么（docs/explanation/ui-projection.rst“渲染分两层”）。
 *
 * 设值器的效果是命令自己陈述的：只改一个字段，新值就是那个参数。所以点下的那一刻就知道该显示什么，记成一项
 * “我发出、还没落定的设定”，视图里那个字段的值取最后一项。什么时候放下看这次提交的版本：回答与回声没有固定的
 * 先后，跟不上的读者直接收到更新的基线、跳过中间版本，别人也可能紧接着改了同一个字段，“等字段变成我点的值”
 * 可能永远等不到。
 */

/** 一次已发出、还没落定的设定。``version`` 在回答到达之前是 null。 */
export interface Pending {
  id: number
  objectId: string
  field: string
  value: FieldView['value']
  /** 点下时页面手里那份状态的一生：换了一生，版本从头数，不能再比。 */
  life: ObjectLife | null
  version: number | null
}

/** 页面此刻手里的那一份：观察到的版本、它的一生与条目的状态。 */
export interface Observed {
  version: number | null
  life: ObjectLife | null
  status: WatchStatus
}

/**
 * 这次设定可以放下了：观察已经跟上这次提交，或者已经没有之后的版本可等。断线、暂停与一帧应用不上时不放下，
 * 等观察回来。被拒与结果未知不在这里：那时发出设定的一方当场放下。
 */
export function settled(pending: Pending, observed: Observed): boolean {
  if (observed.status === 'closed' || observed.status === 'absent') return true
  if (pending.life !== null && observed.life !== null && !sameLife(pending.life, observed.life)) return true
  // 是“不小于”：跟不上的读者跳过中间版本，直接拿到更新的基线。
  return pending.version !== null && observed.version !== null && observed.version >= pending.version
}

/** 视图里有设定在途的字段，值取最后一项；没有在途的设定时原样交回。 */
export function overlay(view: ObjectView, open: readonly Pending[]): ObjectView {
  if (open.length === 0) return view
  return {
    ...view,
    fields: view.fields.map((field) => {
      const last = open.findLast((pending) => pending.field === field.name)
      return last === undefined ? field : { ...field, value: last.value }
    }),
  }
}
