/*
 * 干活多久（src/biz/duration.ts）。门那一页的同一条规则在 Python 里，由 tests/contract/test_clocks.py 与 tests/observer/test_page.py
 * 看着；例子取同样的，两边改了一边，这里或那里就红。
 */
import { expect, test } from 'vite-plus/test'

import { formatDuration, secondsWorked } from '@/biz/duration'

const DUSK = '2026-12-23T11:01:07.500000Z'

test('干活多久不算电脑睡着的那一段', () => {
  const ended = '2026-12-23T12:33:15.800000Z'
  expect(formatDuration(secondsWorked(DUSK, ended, 5401.6))).toBe('126.7 s')
  expect(formatDuration(secondsWorked(DUSK, ended, 0))).toBe('5528.3 s')
})

test('不到一秒写毫秒，毫秒后面的三位也算；钟被往回拨过的算 0', () => {
  expect(formatDuration(secondsWorked(DUSK, '2026-12-23T11:01:07.512400Z', 0))).toBe('12 ms')
  expect(formatDuration(secondsWorked(DUSK, '2026-12-23T11:00:00Z', 0))).toBe('0 ms')
})
