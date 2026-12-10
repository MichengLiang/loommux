import { cloneElement, type ReactElement, type ReactNode } from 'react'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Value } from '../live/matching'
import type { BusinessLook, Businesses } from './businesses'
import { BoundCommand, TaskStatus } from './task-status'
import type { Flight, Intent, Landed, Pin } from './types'
import type { HostingLive, Section } from './use-hosting'

/*
 * 全景：管家此刻的四块——在飞的、排着的组、刚落地的、钉着的（hypermorph 的 docs/explanation/hosting.rst
 * “看板：管家被看见的样子”）。在这里开跑一组、撤回或停掉一件、取下钉着的一组；布置一组、公共配置与业务自己的命令
 * 归应用（它们的参数是业务的），应用把它们放在看板旁边。
 *
 * 区块名是字段的标题，状态的说法是 ValueTitles，一件叫什么是应用那张业务表的事（businesses.ts）；哪一件在看、怎样跳到
 * 它归地址，看板只要应用给一个“这一件的链接”（taskHref）；链接画成什么元素也归应用（renderLink），用 history 路由的应用
 * 交它的 Link，换屏幕不整页重载、不断开观察。在飞的排在最前：全景最先要回答的是“哪几件在飞、各到哪一步”。
 */

/** 一件的链接交给元素的属性。 */
export interface TaskLinkProps {
  href: string
  className: string
  children: ReactNode
}

/**
 * 一件的链接画成什么：base-ui 的 render 惯例（hypermorph-live 交出触发元素同一种写法）——一个元素，看板把链接的属性合并
 * 上去；或者一个收属性、交元素的函数，例如 react-router 的 (props) => <Link to={props.href} {...props} />。
 */
export type LinkRender = ReactElement<Partial<TaskLinkProps>> | ((props: TaskLinkProps) => ReactElement)

export interface HostingBoardProps {
  hosting: HostingLive
  /** 这一件的链接：路由归应用。 */
  taskHref: (taskId: string) => string
  /** 链接画成什么元素；不给时是普通的 <a>。 */
  renderLink?: LinkRender
  businesses?: Businesses
  className?: string
}

export function HostingBoard({ hosting, taskHref, renderLink, businesses = {}, className }: HostingBoardProps) {
  const { state } = hosting
  const grid = className === undefined ? 'grid min-w-0 gap-4' : `grid min-w-0 gap-4 ${className}`
  if (state === null) {
    return (
      <Card className={grid} aria-busy="true">
        <CardHeader>
          <CardTitle>正在连接 {hosting.live.objectId}</CardTitle>
        </CardHeader>
      </Card>
    )
  }
  const row = (id: string, business: string, rest: ReactNode, params?: Record<string, unknown>, now?: unknown) => (
    <TaskRow key={id} id={id} href={taskHref(id)} render={renderLink} look={businesses[business]} params={params} now={now}>
      {rest}
    </TaskRow>
  )
  return (
    <div className={grid} data-hosting={hosting.live.objectId}>
      <Flights hosting={hosting} flights={state.flights} row={row} businesses={businesses} />
      <Queued hosting={hosting} queued={state.queued} row={row} />
      <Block hosting={hosting} name="recent" count={state.recent.length}>
        <LandedList hosting={hosting} items={state.recent.toReversed()} row={row} />
      </Block>
      <Pinned hosting={hosting} pinned={state.pinned} row={row} />
    </div>
  )
}

type Row = (id: string, business: string, rest: ReactNode, params?: Record<string, unknown>, now?: unknown) => ReactNode

/** 一块：标题是字段的标题，旁边是几件；空的写“无”。 */
function Block({ hosting, name, count, children }: { hosting: HostingLive; name: Section; count: number; children: ReactNode }) {
  const field = hosting.field(name)
  return (
    <Card className="min-w-0" data-section={name}>
      <CardHeader>
        <CardTitle>
          {field?.title ?? name}
          <span className="ml-2 text-sm font-normal text-muted-foreground tabular-nums">{count}</span>
        </CardTitle>
      </CardHeader>
      <CardContent>{count === 0 ? <p className="text-sm text-muted-foreground">无</p> : children}</CardContent>
    </Card>
  )
}

/** 一件的链接：应用给了 render 就照它画，没给是普通的 <a>。 */
function TaskLink({ render, ...props }: TaskLinkProps & { render: LinkRender | undefined }) {
  if (render === undefined) return <a {...props} />
  return typeof render === 'function' ? render(props) : cloneElement(render, props)
}

/** 一件的一行：编号是链接，旁边是业务表给的名字，其后是这一块自己的内容。 */
function TaskRow({ id, href, render, look, params, now, children }: { id: string; href: string; render: LinkRender | undefined; look: BusinessLook | undefined; params?: Record<string, unknown>; now?: unknown; children: ReactNode }) {
  const label = params === undefined ? null : look?.label?.(params, now)
  return (
    <li className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 py-2 first:pt-0 last:pb-0" data-task={id}>
      <TaskLink render={render} href={href} className="font-mono text-sm underline-offset-4 hover:underline">
        {id}
      </TaskLink>
      {label != null && <span className="min-w-0 wrap-anywhere">{label}</span>}
      {children}
    </li>
  )
}

function Flights({ hosting, flights, row, businesses }: { hosting: HostingLive; flights: Record<string, Flight>; row: Row; businesses: Businesses }) {
  const cancel = hosting.command('cancel')
  const entries = Object.entries(flights)
  return (
    <Block hosting={hosting} name="flights" count={entries.length}>
      <ul className="divide-y">
        {entries.map(([id, flight]) =>
          row(
            id,
            flight.business,
            <>
              <TaskStatus hosting={hosting} status={flight.phase} />
              <span className="text-sm text-muted-foreground">{flight.group}</span>
              <Saying flight={flight} look={businesses[flight.business]} />
              {cancel !== undefined && flight.phase === 'flying' && <BoundCommand command={cancel} live={hosting.live} values={{ task_id: id }} />}
            </>,
            flight.params,
            flight.now,
          ),
        )}
      </ul>
    </Block>
  )
}

/** 在飞的一件此刻在说什么：业务表的摘要；没有时是最后长的那条输出的最后一行，悬停看全。 */
function Saying({ flight, look }: { flight: Flight; look: BusinessLook | undefined }) {
  if (look?.summary !== undefined) return <span className="min-w-0 basis-full text-sm wrap-anywhere">{look.summary(flight.now)}</span>
  const line = flight.latest === null ? '' : (flight.streams[flight.latest] ?? '').trimEnd().split('\n').at(-1)
  if (!line) return null
  return (
    <span className="min-w-0 basis-full truncate text-sm text-muted-foreground" title={line}>
      {line}
    </span>
  )
}

function Queued({ hosting, queued, row }: { hosting: HostingLive; queued: Record<string, Intent[]>; row: Row }) {
  const start = hosting.command('start')
  const cancel = hosting.command('cancel')
  const groups = Object.entries(queued)
  return (
    <Block hosting={hosting} name="queued" count={groups.reduce((sum, [, intents]) => sum + intents.length, 0)}>
      <div className="grid gap-4">
        {groups.map(([group, intents]) => (
          <section key={group} className="grid min-w-0 gap-2" data-group={group} aria-label={group}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium wrap-anywhere">{group}</span>
              <span className="text-sm text-muted-foreground tabular-nums">{intents.length}</span>
              {start !== undefined && <BoundCommand command={start} live={hosting.live} values={{ group }} />}
            </div>
            <ul className="divide-y">
              {intents.map((intent) =>
                row(intent.id, intent.business, cancel !== undefined && <BoundCommand command={cancel} live={hosting.live} values={{ task_id: intent.id }} />, intent.params, null),
              )}
            </ul>
          </section>
        ))}
      </div>
    </Block>
  )
}

/** 落了地的几件，新的在前：结局、所属的组，与最后长的那条输出的末尾或错误。 */
function LandedList({ hosting, items, row }: { hosting: HostingLive; items: Landed[]; row: Row }) {
  return (
    <ul className="divide-y">
      {items.map((item) =>
        row(
          item.id,
          item.business,
          <>
            <TaskStatus hosting={hosting} status={item.ending} />
            <span className="text-sm text-muted-foreground">{item.group}</span>
            {(item.error ?? item.excerpt) && (
              <span className={`min-w-0 basis-full truncate text-sm ${item.error === null ? 'text-muted-foreground' : 'text-destructive'}`} title={item.error ?? item.excerpt}>
                {item.error ?? item.excerpt}
              </span>
            )}
          </>,
        ),
      )}
    </ul>
  )
}

function Pinned({ hosting, pinned, row }: { hosting: HostingLive; pinned: Record<string, Pin>; row: Row }) {
  const unpin = hosting.command('unpin')
  const groups = Object.entries(pinned)
  return (
    <Block hosting={hosting} name="pinned" count={groups.length}>
      <div className="grid gap-4">
        {groups.map(([group, pin]) => (
          <section key={group} className="grid min-w-0 gap-2" data-group={group} aria-label={group}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium wrap-anywhere">{group}</span>
              <span className="text-sm text-muted-foreground">
                {pin.by} · <Value shape={hosting.pin('at') ?? { kind: 'time', marks: [] }} value={pin.at} inline />
              </span>
              {unpin !== undefined && <BoundCommand command={unpin} live={hosting.live} values={{ group }} />}
            </div>
            {pin.items.length === 0 ? (
              <p className="text-sm text-muted-foreground">无</p>
            ) : (
              <LandedList hosting={hosting} items={pin.items} row={row} />
            )}
          </section>
        ))}
      </div>
    </Block>
  )
}
