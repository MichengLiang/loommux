/*
 * 对着世界的那一层里扮守护者的一方（docs/explanation/testing.rst 的“页面的测试：给定状态的，与接守护者的”）。它在 Hypermorph 的
 * 假后端（@hypermorph/world）里开出守护者交给页面的几个对象：daemon、board、presence 与各台 kernel；页面会按的几条命令，它照
 * 守护者的样子回答。
 *
 * 它不替守护者判断什么。哪些合清理的条件、收不收、一格怎样执行、交回那一页怎样写，都是守护者的判断，由 Python 的测试与
 * e2e-daemon 里接真守护者的那几条证明。这里由用例说此刻有什么、接着发生了什么。页面读到的形状与真守护者交出的相同：类的描述
 * 与状态的类型取自领域类的生成物（scripts/export_generated.py 写出、Python 的测试核对它们没有过时），不可用表与拒绝的原话照
 * 守护者的守卫与 public_errors 抄来。
 */
import { readFileSync } from 'node:fs'

import type {
  BoardState,
  Cell,
  CellStatus,
  DaemonState,
  Entry,
  KernelState,
  Line,
  Machine,
  PresenceState,
  Row,
  Segment,
  Watch,
} from '@/biz/objects.generated'

import { Refusal, type Stage, type World } from '../hypermorph/world/index.js'
import type { DescriptorMessage, JsonValue } from '../hypermorph/protocol.js'

/** 四个类的描述：just generated 从领域类写出（descriptors=）。 */
const DESCRIPTORS = JSON.parse(
  readFileSync(new URL('./descriptors.generated.json', import.meta.url), 'utf8'),
) as Record<'Daemon' | 'Board' | 'Presence' | 'Kernel', DescriptorMessage>

/** 守护者的 public_errors 在线上的标识：模块加类名，与真守护者的错误信封相同。 */
const REFUSED = 'loommux.contract.refusals'

/**
 * 守护者交出的时刻是带时区的 ISO 文本；页面按它算多久以前、按它排“最后操作”，或原样交回去比较。连着几步落在同一毫秒时排序就
 * 定不下来，所以每取一次至少往后一毫秒：用例里先做的事，时刻也在先。
 */
let clock = 0
const now = () => {
  clock = Math.max(clock + 1, Date.now())
  return new Date(clock).toISOString()
}

/** 一段时刻以前（毫秒）：守护者上一次见到这一家，或别的过去的事。 */
export const ago = (milliseconds: number) => new Date(Date.now() - milliseconds).toISOString()

/** 一张图：展示交来的 bundle；PNG 是 base64。 */
export const picture = (png: string, alt: string): Segment => ({
  data: { 'image/png': png, 'text/plain': alt },
})

/** Agent 读到的那一页（门上的 GET kernels/{id}/cells/{n}/page）：几块字或图，与有没有省略。 */
export interface AgentPage {
  blocks: ({ text: string } | { mime: string; data: string; alt: string })[]
  omitted: boolean
}

interface Written {
  cell: Cell
  /** null：历史库里还没写下它的输出。 */
  output: Segment[] | null
}

/** 一台 kernel：它在世界里的对象，与这一生的格子。 */
export class Kernel {
  readonly keeper: Keeper
  readonly id: string
  readonly stage: Stage<KernelState>
  /** 这一生开始执行过的格子，按号；槽位上那一格也在里面。 */
  readonly #written = new Map<number, Written>()
  #cells = 0

  constructor(
    keeper: Keeper,
    id: string,
    state: Partial<KernelState> & Pick<KernelState, 'description'>,
  ) {
    this.keeper = keeper
    this.id = id
    this.stage = keeper.world.open<KernelState>(id, DESCRIPTORS.Kernel, {
      state: {
        cwd: `/work/${id}`,
        start_dir: `/work/${id}`,
        pid: 4000 + keeper.kernels.size,
        python: '3.13.18',
        ipython: '9.19.1',
        launch: 1,
        touched: now(),
        output: [],
        glance_output: [],
        watches: {},
        notices: [],
        mailbox: [],
        status: 'idle',
        ...state,
      },
    })
    this.#guard()
    this.stage
      .on('contents', ({ first, last }) => wire(this.#rows(first, last).map(lineOf)))
      .on('history', ({ first, last, ticket }) => wire(this.#history(first, last, ticket)))
      .on('recycle', ({ seen }) => this.#recycle(seen as string | null | undefined))
      // 页面上交的一格：默认当场跑完、没有输出，像一句很快的代码；用例要它停在半路或有输出时，自己登记 submit 的回答。
      .on('submit', ({ source }) => {
        const ticket = this.begin(String(source))
        this.end()
        return ticket
      })
  }

  get state(): KernelState {
    return this.stage.state
  }

  /** 交一格，它开始执行：槽位换成它，输出从 output 开始。交回票号。 */
  begin(source: string, output: Segment[] | string = []): string {
    const previous = this.state.cell
    if (previous !== null && previous.number !== null)
      this.#written.set(previous.number, { cell: previous, output: this.state.output })
    this.#cells += 1
    const number = this.#cells
    const cell: Cell = {
      ticket: `cell-${number}`,
      number,
      source,
      status: 'running',
      error: null,
      full_output: false,
      expectation: null,
      started: now(),
      finished: null,
      unread: null,
      moved: null,
    }
    this.#written.set(number, { cell, output: null })
    this.#set({ cell, output: segments(output), status: 'busy', touched: now() })
    return cell.ticket
  }

  /** 正在执行的那一格又写了一段。 */
  write(text: string) {
    this.stage.update([{ operation: 'append', path: '/output', value: text }])
  }

  /** 正在执行的那一格结束。 */
  end(status: CellStatus = 'ok', error: string | null = null) {
    const cell: Cell = { ...this.state.cell!, status, error, finished: now() }
    this.#written.set(cell.number!, { cell, output: this.state.output })
    this.#set({ cell, status: 'idle' })
  }

  /** 交一格并让它跑完：begin 加 end。 */
  run(source: string, output: Segment[] | string = [], status: CellStatus = 'ok') {
    this.begin(source, output)
    this.end(status, status === 'error' ? 'Error' : null)
  }

  /** 历史库里这一格的输出还没写下（kernel 里的记录线程没赶上）。 */
  unwritten(number: number) {
    this.#written.set(number, { ...this.#written.get(number)!, output: null })
  }

  /** 一个监视此刻的样子。 */
  watch(name: string, watch: Partial<Watch> & Pick<Watch, 'status'>) {
    const before: Watch = this.state.watches[name] ?? {
      status: 'running',
      output: [],
      error: null,
      ticket: this.state.cell?.ticket ?? null,
      full_output: false,
      started: now(),
      finished: null,
      kind: 'plain',
      remind: null,
      belongs: this.state.cell?.ticket ?? null,
      delivered: false,
      reminded_by: null,
      cancelling: false,
      moved: null,
    }
    this.#set({ watches: { ...this.state.watches, [name]: { ...before, ...watch } } })
  }

  /** Agent 读到的那一页：第 number 格。 */
  page(number: number, page: AgentPage) {
    this.keeper.pages.set(`${this.id}#${number}`, page)
  }

  /** 改几样，看板上它那一行与不可用表跟着变。 */
  #set(patch: Partial<KernelState>) {
    this.stage.set(patch, { unavailable: guards({ ...this.state, ...patch }) })
    this.keeper.row(this)
  }

  #guard() {
    this.stage.guard(guards(this.state))
    this.keeper.row(this)
  }

  #rows(first: unknown, last: unknown): Written[] {
    const from = typeof first === 'number' ? first : 1
    const to = typeof last === 'number' ? last : Number.POSITIVE_INFINITY
    return [...this.#written.entries()]
      .filter(([number]) => number >= from && number <= to)
      .sort(([a], [b]) => a - b)
      .map(([, written]) => written)
  }

  #history(first: unknown, last: unknown, ticket: unknown): Entry[] {
    const rows =
      typeof ticket === 'string'
        ? [...this.#written.values()].filter(({ cell }) => cell.ticket === ticket)
        : this.#rows(first, last)
    return rows.map(({ cell, output }) => ({
      number: cell.number!,
      ticket: cell.ticket,
      status: cell.status,
      started: cell.started,
      finished: cell.finished,
      source: cell.source,
      error: cell.error,
      full_output: cell.full_output,
      notices: [],
      output,
    }))
  }

  #recycle(seen: string | null | undefined) {
    // 守护者的 Kernel.recycle：给了 seen 而它在那以后又被操作过，不收（OperatedSinceError）。
    if (seen != null && seen !== this.state.touched)
      throw new Refusal('这个 kernel 在你看到以后又被操作过，没有回收', {
        identifier: `${REFUSED}.OperatedSinceError`,
      })
    this.keeper.remove(this.id)
  }
}

/** 守护者的守卫（keeper/kernel.py 的 @guard）在这几种状态下的原话。 */
function guards(state: KernelState): Record<string, string> {
  const ready = state.status === 'idle' || state.status === 'busy'
  const table: Record<string, string> = {}
  if (state.status === 'busy' && state.cell !== null)
    table.submit = `In [${state.cell.number}] 还没跑完，跑完才能交下一格：用 wait 等它，或用 look 看一眼`
  if (state.status !== 'busy' || state.cell === null) table.interrupt = '没有正在执行的格子'
  if (!ready) {
    table.submit ??= `kernel ${STATUS_SAID[state.status] ?? '不在'}`
    table.contents = table.history = table.submit
  }
  return table
}
const STATUS_SAID: Record<string, string> = {
  starting: '还在启动',
  restarting: '正在重启',
  stopping: '正在回收',
}

/** 交给世界的命令回答：生成的类型里一张图的 data 是 unknown（任意的 MIME bundle），线上它总是 JSON。 */
const wire = (value: unknown) => value as JsonValue

const segments = (output: Segment[] | string): Segment[] =>
  typeof output === 'string' ? (output === '' ? [] : [output]) : output

/** 同 contract/header.py 的 head：格子头以后第一行有字的。 */
const head = (source: string) =>
  (
    source
      .split('\n')
      .map((line) => line.trim())
      .filter((line) => line !== '')
      .find((line) => !line.startsWith('%%loommux')) ?? ''
  ).slice(0, 120)

const lineOf = ({ cell }: Written): Line => ({
  number: cell.number!,
  ticket: cell.ticket,
  status: cell.status,
  started: cell.started,
  finished: cell.finished,
  head: head(cell.source),
})

/** 一台 kernel 在看板上那一行的读数与在场：这些是守护者量出来、投影出来的，用例照它要的样子给。 */
type Reading = Partial<Pick<Row, 'attendees' | 'last_seen' | 'memory_mib' | 'cpu_percent'>>

/** 守护者交给页面的一整套：daemon、board、presence 与各台 kernel。每条用例一个（e2e/test.ts 的夹具）。 */
export class Keeper {
  readonly daemon: Stage<DaemonState>
  readonly board: Stage<BoardState>
  readonly kernels = new Map<string, Kernel>()
  readonly #readings = new Map<string, Reading>()
  /** Agent 读到的那一页，按“号#格”。 */
  readonly pages = new Map<string, AgentPage>()
  /** 守护者自己的路由上没有回答的请求；夹具在用例结束时断言它是空的。 */
  readonly unanswered: string[] = []
  /** 这些工作目录存在：新建时写别的目录，守护者拒收。 */
  readonly directories = new Set<string>()
  readonly #issued = new Map<string, number>()
  readonly world: World

  constructor(world: World) {
    this.world = world
    this.daemon = world.open<DaemonState>('daemon', DESCRIPTORS.Daemon, {
      state: { python: '/usr/bin/python3.13', startup: [], recycle_when: {}, url: null },
    })
    this.board = world.open<BoardState>('board', DESCRIPTORS.Board, { state: { kernels: {} } })
    world.open<PresenceState>('presence', DESCRIPTORS.Presence, { state: { kernels: {} } })
    this.daemon
      .on('create', ({ description, cwd, parent }) => {
        // 守护者的 Daemon.create：写的工作目录不存在时拒收（NoDirectoryError），原话照它。
        if (typeof cwd === 'string' && cwd !== '' && !this.directories.has(cwd))
          throw new Refusal(`工作目录 ${cwd} 不存在`, { identifier: `${REFUSED}.NoDirectoryError` })
        return this.kernel(String(description), {}, typeof parent === 'string' ? parent : undefined)
          .id
      })
      .on('set_recycle_when', ({ group, condition }, { object }) => {
        const policy = { ...object.state.recycle_when }
        if (condition == null) delete policy[String(group)]
        else policy[String(group)] = condition as DaemonState['recycle_when'][string]
        object.set({ recycle_when: policy })
      })
    // 哪些合条件是守护者的判断（Python 的测试证明）；这里只照组与“在跑的怎样对待”交回名单，不看时间。
    this.board.on('select', ({ group, condition }) => {
      const running = (condition as { running: 'exclude' | 'include' | 'only' }).running
      return [...this.kernels.values()]
        .map(({ id }) => [id, this.board.state.kernels[id]] as const)
        .filter(([, row]) => (row.last_seen === null) === (group === 'undeclared'))
        .filter(([, row]) => (running === 'include' ? true : (running === 'only') === row.running))
        .map(([kernel, row]) => ({ kernel, touched: row.touched }))
    })
  }

  /** 开一台：号照守护者发，顶层从 1 数，孩子是“父号/几”。 */
  kernel(description: string, reading: Reading = {}, parent?: string): Kernel {
    const scope = parent ?? ''
    const next = (this.#issued.get(scope) ?? 0) + 1
    this.#issued.set(scope, next)
    const id = parent === undefined ? String(next) : `${parent}/${next}`
    this.#readings.set(id, reading)
    const kernel = new Kernel(this, id, { description })
    this.kernels.set(id, kernel)
    this.row(kernel)
    return kernel
  }

  /** 看板上的读数与在场换成这些。 */
  read(id: string, reading: Reading) {
    this.#readings.set(id, { ...this.#readings.get(id), ...reading })
    this.row(this.kernels.get(id)!)
  }

  /** 这台机器此刻的读数。 */
  machine(machine: Machine) {
    this.board.set({ machine })
  }

  /** 看板上这一台那一行跟上它此刻的样子（守护者的 Board 照 kernel 对象投影，读数与在场另有来处）。 */
  row(kernel: Kernel) {
    // 构造 Kernel 时它还没进 kernels：那时先不画，进了再画。
    if (!this.kernels.has(kernel.id)) return
    const state = kernel.state
    const watching = Object.values(state.watches).filter(
      ({ status }) => status === 'running',
    ).length
    const row: Row = {
      description: state.description,
      status: state.status,
      pid: state.pid,
      launch: state.launch,
      cell: state.cell?.ticket ?? null,
      cell_status: state.cell?.status ?? null,
      watching,
      touched: state.touched,
      running: state.status === 'busy' || watching > 0,
      attendees: 0,
      last_seen: null,
      memory_mib: null,
      cpu_percent: null,
      at: null,
      ...this.#readings.get(kernel.id),
    }
    this.board.set({ kernels: { ...this.board.state.kernels, [kernel.id]: row } })
  }

  /** 收掉一台，连同它的孩子（守护者回收时孩子随父 kernel）。 */
  remove(id: string) {
    const gone = [...this.kernels.keys()].filter((each) => each === id || each.startsWith(`${id}/`))
    const kernels = { ...this.board.state.kernels }
    for (const each of gone) {
      this.kernels.get(each)!.stage.close()
      this.kernels.delete(each)
      delete kernels[each]
    }
    this.board.set({ kernels })
  }

  /** 守护者自己的路由：GET /kernels/{id}/cells/{n}/page。 */
  answerPage(url: URL): { status: number; body: string } {
    const matched = /^\/kernels\/([^/]+)\/cells\/(\d+)\/page$/.exec(url.pathname)
    const page = matched && this.pages.get(`${decodeURIComponent(matched[1])}#${matched[2]}`)
    if (!page) {
      this.unanswered.push(`GET ${url.pathname}`)
      return { status: 404, body: `the keeper has no page for ${url.pathname}` }
    }
    return { status: 200, body: JSON.stringify(page) }
  }
}
