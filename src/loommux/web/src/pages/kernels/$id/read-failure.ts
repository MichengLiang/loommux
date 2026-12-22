/* 列格子、取旧的一格都是只读的命令：没有收到回答就是没有取到，没有“执行了没有”这回事（docs/explanation/pages.rst 的“Kernel 详情：一屏里的三栏”）。 */
import { commandFailure } from '@/components/live/use-live'

/** 为什么没有取到；接在“没有取到：”“没有列全：”后面。 */
export function readFailure(error: unknown): string {
  const failed = commandFailure(error)
  return failed.failure === 'unknown' ? '没有收到回答' : failed.message
}
