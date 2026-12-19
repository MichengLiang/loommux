/*
 * 按号找（src/biz/find.ts）认整节：号与号互为前缀（1、10、1/1），页面上要开十几台 kernel 才摆得出这些号，这里直接比。
 * 页面上那一头由 e2e/kernels.spec.ts 看着：按号找带出整组。
 */
import { expect, test } from 'vite-plus/test'

import { matches } from '@/biz/find'

test('按号找认整节：1 得到 1 与它那一组，不得到 10、21、2/1；描述按子串、不分大小写', () => {
  const ids = ['1', '1/1', '10', '21', '2/1', '11/1']
  expect(ids.filter((id) => matches(id, undefined, '1'))).toEqual(['1', '1/1'])
  expect(ids.filter((id) => matches(id, undefined, ' 1/1 '))).toEqual(['1/1'])
  expect(matches('10', '跑 1 号的测试', '1')).toBe(true)
  expect(matches('3', 'Zebra', 'zeb')).toBe(true)
  expect(matches('3', 'Zebra', '   ')).toBe(true)
  expect(matches('3', undefined, 'zeb')).toBe(false)
})
