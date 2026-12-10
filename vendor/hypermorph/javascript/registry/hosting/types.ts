import type { ObjectHandle, HandleContract } from "@hypermorph/node";
// 由 hypermorph.clients.typescript_projection 从领域类生成；领域改动后重新生成，不要手改。
export type Intent = { id: string; business: string; params: { [key: string]: unknown } };
export type Phase = "flying" | "cancelling";
export type Flight = { group: string; business: string; params: { [key: string]: unknown }; phase: Phase; streams: { [key: string]: string }; latest: string | null; log: Array<string>; now: unknown; version: number | null };
export type Ending = "completed" | "failed" | "cancelled" | "interrupted";
export type Landed = { id: string; group: string; business: string; ending: Ending; excerpt: string; error: string | null };
export type Pin = { by: string; at: string; limit: number; items: Array<Landed> };
export type Detail = { id: string; group: string; business: string; params: { [key: string]: unknown }; ending: "flying" | "completed" | "failed" | "cancelled" | "interrupted"; phase: Phase | null; streams: { [key: string]: string }; log: Array<string>; now: unknown; version: number | null; settings: { [key: string]: unknown } | null; error: string | null };
export type Record = { id: string; group: string; business: string; params: { [key: string]: unknown }; ending: "flying" | "completed" | "failed" | "cancelled" | "interrupted"; version: number | null; settings: { [key: string]: unknown } | null; now: unknown; error: string | null; started: number; ended: number | null };
export type DeclaredName = "Detail" | "Ending" | "Flight" | "Intent" | "Landed" | "Phase" | "Pin" | "Record" | "ValueTitles";
export interface HostingState {
  concurrency: number;
  version: number;
  secrets: { [key: string]: string };
  queued: { [key: string]: Array<Intent> };
  flights: { [key: string]: Flight };
  recent: Array<Landed>;
  pinned: { [key: string]: Pin };
}
export interface HostingHandle extends ObjectHandle<HostingState> {
  configure(values?: { concurrency?: number | null }): Promise<number>;
  start(values: { group: string }): Promise<number>;
  cancel(values: { task_id: string }): Promise<void>;
  detail(values: { task_id: string }): Promise<Detail>;
  history(values?: { group?: string | null; limit?: number }): Promise<Array<Record>>;
  pin(values: { group: string; limit?: number }): Promise<number>;
  unpin(values: { group: string }): Promise<void>;
}
export const HostingContract: HandleContract<HostingHandle> = {
  "contract": "bd9d2b940735d99230a36830ab89e2f09f4cd26127e0adb1607bfbca3d9b90c1"
};
