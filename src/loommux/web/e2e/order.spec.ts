/*
 * 号的先后（src/biz/group.ts 的 byGroup）：逐节按数值比。看板的表格与卡片都照它排，按组排的那条 e2e 看得到它接在页面上；
 * 要在页面上看到第 10 台得开十台 kernel，这里直接比号，所以从 @playwright/test 取 test，不起守护者（fixtures.ts 的 daemon）。
 */
import { expect, test } from '@playwright/test'

import { byGroup } from '../src/biz/group.js'

test('号逐节按数值排：9 在 10 前，孩子紧跟父 kernel，7/9 在 7/10 前', () => {
  const ids = ['10', '7/10', '2', '7', '9', '7/9', '7/1/2', '7/1', '11/1', '11']
  expect([...ids].sort(byGroup)).toEqual([
    '2',
    '7',
    '7/1',
    '7/1/2',
    '7/9',
    '7/10',
    '9',
    '10',
    '11',
    '11/1',
  ])
})
