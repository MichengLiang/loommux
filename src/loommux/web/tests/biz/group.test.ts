/*
 * 号的结构（src/biz/group.ts）：要在页面上看到第 10 台、第 11 台得开十几台 kernel，这里直接比号。页面上那一头由
 * e2e/kernels.spec.ts 看着：孩子紧跟父 kernel、缩进一层，那几台的号只到 1/1 与 2。
 */
import { expect, test } from 'vite-plus/test'

import { byGroup, depthOf, descendantsOf } from '@/biz/group'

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

test('一组是号的路径前缀加 /：1 的孩子是 1/1、1/10 与 1/1/2，不是 11 与 11/1', () => {
  const ids = ['1', '1/1', '1/10', '1/1/2', '11', '11/1', '2/1']
  expect(descendantsOf(ids, '1')).toEqual(['1/1', '1/10', '1/1/2'])
  expect(descendantsOf(ids, '1/1')).toEqual(['1/1/2'])
  expect(descendantsOf(ids, '11')).toEqual(['11/1'])
  expect(['1', '1/10', '1/1/2'].map(depthOf)).toEqual([0, 1, 2])
})
