import type {
  DescriptorCache,
  ObjectDescriptor,
  ObjectLife,
  ObjectWatch,
  WatchConnection,
  WatchDeclaration,
  WatchEntry,
  WatchHold,
  WatchStatus,
} from '@hypermorph/state'
import { openDescriptorCache, openObjectWatch } from '@hypermorph/state'
import { createContext, useContext, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'

/*
 * 页面的对象观察：整页一份 ObjectWatch，组件挂载期间持有自己看的对象。
 *
 * 浏览器在 HTTP/1.1 下对同一来源只保持约六条连接，所以一页只开一条观察流
 * （见 Hypermorph 的 observation-multiplexing）。看哪些对象不再由屏幕预先声明：
 * 卡片挂载就持有，卸载就释放，折叠的面板暂停（见 object-watch）；
 * @hypermorph/state 把同一时刻的变化合成一次声明，其余卡片不受打扰。
 *
 * 描述在对象打开期间不变，整页一份描述缓存（@hypermorph/state 的 openDescriptorCache）：
 * 按身份请求一次，只记住成功的那份，与观察的持有同生同灭。
 *
 * 服务重启时（开发时改了 Python，或升级），这一代的观察收到 ended：那个 Runtime 结束了，面板停在最终状态。
 * 页面是这个地址的长期视图，所以 provider 另开一份观察去敲门，敲开了就整页换一代——新的观察、新的描述缓存
 * ——再关掉旧的。观察与描述都在这里创建，只有这里能让两者一起换；持有它们的件依赖里本来就有这两样，换了就
 * 各自重新持有，子树不重新挂载，布局与写到一半的输入都还在（见 Hypermorph 的 observation-restart）。
 */

export type { ObjectLife, WatchConnection, WatchDeclaration, WatchStatus }

export interface Watched extends WatchEntry {
  descriptor: ObjectDescriptor | null
}

const WatchContext = createContext<ObjectWatch | null>(null)
const DescriptorContext = createContext<DescriptorCache | null>(null)
const CallerContext = createContext<string | null>(null)
const BaseUrlContext = createContext('')
// 页面藏起时这一页的持有都暂停：后台标签页没有人在看，收到的帧只是攒着等被下一份基线盖掉。
const PageHiddenContext = createContext(false)

function subscribeVisibility(onChange: () => void) {
  document.addEventListener('visibilitychange', onChange)
  return () => document.removeEventListener('visibilitychange', onChange)
}

function usePageHidden(enabled: boolean): boolean {
  const hidden = useSyncExternalStore(enabled ? subscribeVisibility : idle, () => document.visibilityState === 'hidden')
  return enabled && hidden
}

/**
 * ``caller`` 是这一页背后是谁：页面的命令都带着它，声明了调用者参数的命令据此署名（见
 * Hypermorph 的 ui-projection-caller）。它属于这一页与服务的连接，不属于某一条命令；换人时
 * 换掉它，观察流不必重开。
 *
 * ``baseUrl`` 是对象协议挂在哪里：页面与协议同源，但不一定在根路径——嵌进别人的宿主时，
 * 检查器这样的页面挂在 ``/console`` 一类的子路径下，观察、描述与命令都要到那里去找。
 * 默认空串，即协议在根路径。
 */
interface Generation {
  watch: ObjectWatch
  descriptors: DescriptorCache
}

function generation(baseUrl: string): Generation {
  return { watch: openObjectWatch({ baseUrl }), descriptors: openDescriptorCache({ baseUrl }) }
}

export function WatchProvider({
  children,
  caller = null,
  baseUrl = '',
  pauseWhenHidden = true,
}: {
  children: ReactNode
  caller?: string | null
  baseUrl?: string
  pauseWhenHidden?: boolean
}) {
  const [page, setPage] = useState<Generation | null>(null)
  const hidden = usePageHidden(pauseWhenHidden)
  useEffect(() => {
    let current = generation(baseUrl)
    let knocking: ObjectWatch | null = null
    let stopKnocking = () => {}
    // 这一代结束以后敲门：新的观察在服务回来之前一直连不上（浏览器或状态库按退避重连），连上就换成它。
    const follow = () => {
      if (current.watch.connection !== 'ended' || knocking !== null) return
      const candidate = openObjectWatch({ baseUrl })
      knocking = candidate
      stopKnocking = candidate.subscribe(() => {
        if (candidate.connection !== 'open') return
        stopKnocking()
        knocking = null
        const ended = current.watch
        current = { watch: candidate, descriptors: openDescriptorCache({ baseUrl }) }
        stopFollowing()
        stopFollowing = current.watch.subscribe(follow)
        setPage(current)
        ended.close()
      })
    }
    let stopFollowing = current.watch.subscribe(follow)
    setPage(current)
    return () => {
      stopFollowing()
      stopKnocking()
      knocking?.close()
      current.watch.close()
    }
  }, [baseUrl])
  return (
    <WatchContext value={page?.watch ?? null}>
      <DescriptorContext value={page?.descriptors ?? null}>
        <BaseUrlContext value={baseUrl}>
          <CallerContext value={caller}>
            <PageHiddenContext value={hidden}>{children}</PageHiddenContext>
          </CallerContext>
        </BaseUrlContext>
      </DescriptorContext>
    </WatchContext>
  )
}

/** 这一页声明的调用者；没有声明时是 null。 */
export function useCaller(): string | null {
  return useContext(CallerContext)
}

/** 对象协议挂在哪里（``WatchProvider`` 的 ``baseUrl``）；页面自己的其他请求也以它为前缀。 */
export function useBaseUrl(): string {
  return useContext(BaseUrlContext)
}

const UNWATCHED: WatchEntry = { snapshot: null, status: 'unwatched', frame: null, failure: null, life: null }
const idle = () => () => {}

/**
 * 挂载期间持有对象；``paused`` 变化时暂停或恢复这一个持有者。
 *
 * 页面藏起时（``WatchProvider`` 的 ``pauseWhenHidden``\ ，默认开着）这个持有者也暂停：实际暂停是自己的 ``paused`` 或页面藏起。
 *
 * ``objectId`` 为 null 时不持有，读到的是未观察的条目。组件比它看的对象活得长时（对象
 * 出生之前、结束以后它仍挂着），按此刻的状态传入身份或 null，不要在子组件里持有、再经
 * effect 把条目抄进上层的 state：每一份更新都会多一轮渲染，成串到达的高频流会越过
 * React 的嵌套更新上限。
 */
export function useWatched(objectId: string | null, paused = false): Watched {
  const watch = useContext(WatchContext)
  const descriptors = useContext(DescriptorContext)
  const pageHidden = useContext(PageHiddenContext)
  const pausing = paused || pageHidden
  const hold = useRef<WatchHold | null>(null)
  // 持有只随观察与对象重建；暂停由下一个 effect 跟随，切换暂停不会释放再持有。
  // 描述与观察一起持有、一起释放：最后一个持有者离开时两边都丢掉这个身份。
  useEffect(() => {
    if (watch === null || descriptors === null || objectId === null) return
    const held = watch.hold(objectId, { paused: pausing })
    const described = descriptors.hold(objectId)
    hold.current = held
    return () => {
      held.release()
      described.release()
      hold.current = null
    }
  }, [watch, descriptors, objectId])
  useEffect(() => {
    if (pausing) hold.current?.pause()
    else hold.current?.resume()
  }, [pausing])
  const entry = useSyncExternalStore(watch?.subscribe ?? idle, () => (objectId === null ? UNWATCHED : (watch?.read(objectId) ?? UNWATCHED)))
  // 先看、后打开时第一次请求得到 404：对象在观察里变成 live，说明它已经打开，再取一次。服务被硬杀以后同一份观察
  // 接上新的一生，持有没有释放：手里的描述是旧一生的，也再取一次（描述属于一生，见 openDescriptorCache）。
  const live = entry.status === 'live'
  const life = entry.life
  useEffect(() => {
    if (live && objectId !== null) descriptors?.retry(objectId, life)
  }, [descriptors, objectId, live, life])
  // 描述按身份与条目的一生读出：换成另一个对象、或同一身份换成新对象（新的一生）的那一刻，读到的是 null，
  // 而不是上一个对象的描述。
  const descriptor = useSyncExternalStore(descriptors?.subscribe ?? idle, () =>
    objectId === null ? null : (descriptors?.read(objectId, life).descriptor ?? null),
  )
  return { ...entry, descriptor }
}

export interface Observation {
  declaration: WatchDeclaration | null
  connection: WatchConnection | null
}

/**
 * 这一页的观察本身：看着哪些对象、暂停了哪些，那条流此刻是否连着。
 *
 * 写出“正在看什么”的那一处用它说出“一页一条流”；观察打开之前两者都是 null。声明内容
 * 不变时是同一个冻结对象，可以直接作为外部存储的快照。
 */
export function useObservation(): Observation {
  const watch = useContext(WatchContext)
  const subscribe = watch?.subscribe ?? idle
  const declaration = useSyncExternalStore(subscribe, () => watch?.declaration ?? null)
  const connection = useSyncExternalStore(subscribe, () => watch?.connection ?? null)
  return { declaration, connection }
}

const CONNECTION_TEXT: Record<WatchConnection, string> = { connecting: '正在连接', open: '已连接', ended: '已结束' }

/**
 * 说这一页那条观察流此刻怎样：“一条观察流 · 已连接”。
 *
 * 不带字号与颜色：它放进壳的哪个位置（示例放在侧栏底部那一格），就照那里的规矩排。看着几个对象、暂停了几个，各页说法不同，由页面
 * 用 ``useObservation()`` 自己写。
 */
export function ObservationStatus() {
  const { connection } = useObservation()
  return <span>一条观察流 · {connection ? CONNECTION_TEXT[connection] : '未打开'}</span>
}

/**
 * 宿主里此刻开着哪些对象：挂载期间持有目录，交回每个对象的描述（带着它的一生），按身份排序；还没收到、
 * 断线以后新的一份到达之前是 null。
 *
 * 目录与持有的对象走同一条观察流（Hypermorph 的 watch-directory），一页仍是一条流；几处同时用它时各自持有、
 * 读的是同一份。同一身份关了又开，目录里它的一生随之改变：看的人拿它与自己手里那一生比，就知道来了新的一个。
 */
export function useDirectory(): readonly ObjectDescriptor[] | null {
  const watch = useContext(WatchContext)
  useEffect(() => {
    if (watch === null) return
    const held = watch.holdDirectory()
    return () => held.release()
  }, [watch])
  return useSyncExternalStore(watch?.subscribe ?? idle, () => watch?.directory ?? null)
}
