import type { Shape } from '@hypermorph/view'
import type { ReactNode } from 'react'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Value } from '../live/matching'
import type { Businesses } from './businesses'
import { BoundCommand, statusOf, TaskStatus } from './task-status'
import { type HostingLive, titleOf } from './use-hosting'
import type { Task, TaskSight } from './use-task'

/*
 * 看一件：它此刻在哪里、几条输出在长、日志、此刻的样子与结局（hypermorph 的 docs/explanation/hosting.rst
 * “看板：管家被看见的样子”）。读的是 useTask 交回的那一份，不论这一件排着、在飞还是已经落地；应用在页面上调一次
 * useTask，交给这里，也交给它自己画的部分。
 *
 * 几条输出各是一块跟随底部的滚动区：它们在 flights 里声明了追加，视图模型里是 log，经 <Value> 画；读者停在底部时跟着长，
 * 往上翻着读时留在原处。落了地以后全文从 detail 来，画法不变。成员的名字（输出、日志、此刻、错误）是 Flight、Landed
 * 字段上的标题，一条输出叫什么是业务表的事。
 *
 * 板上没有、档案里也没有的一件（useTask 标成 gone）只写身份与原因：最后一版不再是此刻，画成“排着”、再给停掉的按钮，
 * 屏幕就同时说了两件相反的事。
 */

export interface TaskViewProps {
  hosting: HostingLive
  sight: TaskSight
  /** 在看的那一件：还什么都没看到时标题写它。 */
  taskId: string
  businesses?: Businesses
  className?: string
}

export function TaskView({ hosting, sight, taskId, businesses = {}, className }: TaskViewProps) {
  const { task, fetching, reason } = sight
  const card = className === undefined ? 'min-w-0' : `min-w-0 ${className}`
  const look = task === null ? undefined : businesses[task.business]
  const label = task === null ? null : look?.label?.(task.params, task.now)
  const cancel = hosting.command('cancel')
  const status = task === null ? null : statusOf(task)
  return (
    <Card className={card} data-task={taskId} aria-busy={fetching || (task === null && reason === null) ? 'true' : undefined}>
      <CardHeader>
        <CardTitle className="wrap-anywhere">{label ?? taskId}</CardTitle>
        {task !== null && (
          <CardDescription className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {status !== null && <TaskStatus hosting={hosting} status={status} />}
            {label != null && <span className="font-mono">{taskId}</span>}
            <span>{task.group}</span>
            <span>{task.business}</span>
          </CardDescription>
        )}
        {reason !== null && (
          <p role="alert" className="text-sm text-destructive">
            {reason}
          </p>
        )}
      </CardHeader>
      {task !== null && task.where !== 'gone' && (
        <CardContent className="grid min-w-0 gap-4">
          {cancel !== undefined && (task.where === 'queued' || task.phase === 'flying') && (
            // flex：CommandControl 的根是 flex-col，放在块里会把按钮拉成整行宽。
            <div className="flex">
              <BoundCommand command={cancel} live={hosting.live} values={{ task_id: task.id }} />
            </div>
          )}
          {task.error !== null && (
            <Member title={titleOf(hosting.landed('error'), 'error')}>
              <p role="alert" className="text-sm whitespace-pre-wrap text-destructive wrap-anywhere">
                {task.error}
              </p>
            </Member>
          )}
          <Now hosting={hosting} task={task} businesses={businesses} />
          <Streams hosting={hosting} task={task} names={look?.streams ?? {}} />
          {task.log.length > 0 && (
            // 日志在 Flight 里是一列文字（每次一行），画成一块追加的文字：一行一条，跟随底部，与输出同一种读法。
            // <Value> 不画形状上的标题，名字由 Member 写，与此刻、输出一样。
            <Member title={titleOf(hosting.flight('log'), 'log')}>
              <Value shape={{ kind: 'log', marks: [] }} value={task.log.join('\n')} />
            </Member>
          )}
        </CardContent>
      )}
    </Card>
  )
}

function Member({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid min-w-0 gap-1" aria-label={title}>
      <h3 className="text-sm text-muted-foreground">{title}</h3>
      {children}
    </section>
  )
}

/** 此刻的样子：业务表的画法，没有时经 <Value> 照此刻的形状画（Any 在视图模型里是 unknown，照原样）。还没有此刻时不画。 */
function Now({ hosting, task, businesses }: { hosting: HostingLive; task: Task; businesses: Businesses }) {
  const Drawn = businesses[task.business]?.Now
  if (Drawn !== undefined) return <Drawn task={task} />
  if (task.now === null || task.now === undefined) return null
  const shape = hosting.flight('now')
  return (
    <Member title={titleOf(shape, 'now')}>
      <Value shape={shape ?? { kind: 'unknown', schema: null, marks: [] }} value={task.now} />
    </Member>
  )
}

/** 几条输出并排（宽屏两列）：业务表列出的照它的顺序在前，其余照出现的顺序。 */
function Streams({ hosting, task, names }: { hosting: HostingLive; task: Task; names: Record<string, string> }) {
  const present = Object.keys(task.streams)
  const order = [...Object.keys(names).filter((name) => present.includes(name)), ...present.filter((name) => !Object.hasOwn(names, name))]
  if (order.length === 0) return null
  const streams = hosting.flight('streams')
  const one: Shape = streams?.kind === 'mapping' ? streams.values : { kind: 'log', marks: [] }
  return (
    <Member title={titleOf(streams, 'streams')}>
      <div className={order.length > 1 ? 'grid min-w-0 gap-3 md:grid-cols-2' : 'grid min-w-0'} data-streams={order.join(' ')}>
        {order.map((name) => (
          <div key={name} className="grid min-w-0 gap-1" data-stream={name}>
            <span className="text-sm">{names[name] ?? name}</span>
            <Value shape={{ ...one, title: names[name] ?? name }} value={task.streams[name]} />
          </div>
        ))}
      </div>
    </Member>
  )
}
