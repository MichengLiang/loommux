import type { ObjectHandle, HandleContract } from "@hypermorph/node";
// 由 hypermorph.clients.typescript_projection 从领域类生成；领域改动后重新生成，不要手改。
export type Minutes = number;
export type Filter = { idle_minutes: Minutes | null; away_minutes: Minutes | null; running: "exclude" | "include" | "only" };
export type Policy = { [key: string]: Filter };
export type KernelDescription = string;
export type KernelStatus = "starting" | "idle" | "busy" | "restarting" | "stopping" | "dead" | "failed";
export type CellStatus = "queued" | "running" | "ok" | "error" | "aborted" | "lost";
export type Memory = number;
export type Cpu = number;
export type Row = { description: string; status: KernelStatus; pid: number | null; launch: number; cell: string | null; cell_status: CellStatus | null; watching: number; touched: string; running: boolean; attendees: number; last_seen: string | null; memory_mib: Memory | null; cpu_percent: Cpu | null; at: string | null };
export type Machine = { available_mib: number; total_mib: number; cpu_percent: number };
export type Pick = { kernel: string; touched: string };
export type Seen = { attendees: number; hosts: Array<number>; last_seen: string };
export type Expectation = { done_within: number; longest_quiet: number };
export type Moved = string | null;
export type Cell = { ticket: string; number: number | null; source: string; status: CellStatus; error: string | null; full_output: boolean; expectation: Expectation | null; started: string | null; finished: string | null; asleep: number; owed: boolean; moved: Moved };
export type Display = { data: { [key: string]: unknown } };
export type Output = Array<string | Display>;
export type WatchStatus = "running" | "ok" | "error" | "cancelled" | "lost";
export type WatchKind = "plain" | "appointment" | "service";
export type Watch = { status: WatchStatus; output: Output; error: string | null; ticket: string | null; full_output: boolean; started: string | null; finished: string | null; asleep: number; kind: WatchKind; remind: string | null; belongs: string | null; delivered: boolean; reminded_by: string | null; cancelling: boolean; moved: Moved };
export type Word = { number: number; text: string; wakes: boolean };
export type Segment = string | Display;
export type Entry = { number: number; ticket: string | null; status: CellStatus | null; started: string | null; finished: string | null; asleep: number | null; source: string; error: string | null; full_output: boolean | null; notices: Array<Word> | null; output: Array<Segment> | null };
export type Line = { number: number; ticket: string | null; status: CellStatus | null; started: string | null; finished: string | null; asleep: number | null; head: string };
export type DeclaredName = "Filter" | "KernelDescription" | "Minutes" | "Policy" | "CellStatus" | "Cpu" | "KernelId" | "KernelStatus" | "Machine" | "Memory" | "Pick" | "Row" | "Seen" | "Cell" | "Display" | "Entry" | "Expectation" | "Line" | "Moved" | "Output" | "Segment" | "Watch" | "WatchKind" | "WatchName" | "WatchStatus" | "Word" | "ValueTitles" | "ValueDescriptions" | "Unit" | "Language";
export interface DaemonState {
  python: string;
  boundary: string;
  code: string;
  startup: Array<string>;
  recycle_when: Policy;
  url: string | null;
}
export interface DaemonHandle extends ObjectHandle<DaemonState> {
  create(values: { description: KernelDescription; cwd?: string | null; parent?: string | null }): Promise<string>;
  refresh_code(): Promise<string>;
  set_recycle_when(values: { group: "declared" | "undeclared"; condition?: Filter | null }): Promise<void>;
}
export const DaemonContract: HandleContract<DaemonHandle> = {
  "contract": "d7f7ecca60e100b49a4fe9353e98161aa27ca5ed3526ccfefbd23132021f2a2e"
};
export interface BoardState {
  kernels: { [key: string]: Row };
  machine: Machine | null;
}
export interface BoardHandle extends ObjectHandle<BoardState> {
  select(values: { group: "declared" | "undeclared"; condition: Filter }): Promise<Array<Pick>>;
}
export const BoardContract: HandleContract<BoardHandle> = {
  "contract": "cd04a1100622369b5cb6fadba7a9bc2380f3e036d751a389ec00ac8cc2f33179"
};
export interface PresenceState {
  kernels: { [key: string]: Seen };
}
export interface PresenceHandle extends ObjectHandle<PresenceState> {
  heartbeat(values: { kernel: string }): Promise<void>;
}
export const PresenceContract: HandleContract<PresenceHandle> = {
  "contract": "7b1267a4492970311edcb47ee1afc7bcf54616770d22dad2459a688b0400a23d"
};
export interface KernelState {
  description: KernelDescription;
  status: KernelStatus;
  cwd: string;
  start_dir: string;
  pid: number | null;
  python: string | null;
  ipython: string | null;
  launch: number;
  touched: string;
  cell: Cell | null;
  output: Output;
  glance: Cell | null;
  glance_output: Output;
  watches: { [key: string]: Watch };
  notices: Array<Word>;
  mailbox: Array<Word>;
  heard: number;
  error: string | null;
}
export interface KernelHandle extends ObjectHandle<KernelState> {
  submit(values: { source: string; full_output?: boolean; done_within?: number | null; longest_quiet?: number | null }): Promise<string>;
  look(values: { source: string; full_output?: boolean }): Promise<string>;
  history(values?: { first?: number; last?: number | null; ticket?: string | null }): Promise<Array<Entry>>;
  contents(values?: { first?: number; last?: number | null }): Promise<Array<Line>>;
  delivered(values: { names: Array<string>; cell?: string | null; heard?: number }): Promise<void>;
  left(values: { ticket: string; heard: number }): Promise<void>;
  interrupt(): Promise<void>;
  post(values: { text: string }): Promise<void>;
  set_description(values: { description: KernelDescription }): Promise<void>;
  restart(): Promise<void>;
  recycle(values?: { seen?: string | null }): Promise<void>;
}
export const KernelContract: HandleContract<KernelHandle> = {
  "contract": "4b1241af9cf228ffac516868d3958e2e4b134fb95729f919ea67efe37fd5b2da"
};
