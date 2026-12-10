import test from 'node:test'
import assert from 'node:assert/strict'
import { overlay, settled, type Observed, type Pending } from '../live/pending.ts'

const life = { runtime: 'r1', order: 3 }
const lamp = (version: number | null, value = true): Pending => ({ id: 1, objectId: 'pot', field: 'lamp', value, life, version })
const live = (version: number | null, other = life): Observed => ({ version, life: other, status: 'live' })

test('a setting waits for its answer, then for the observation to reach the commit', () => {
  assert.equal(settled(lamp(null), live(5)), false)
  assert.equal(settled(lamp(6), live(5)), false)
  assert.equal(settled(lamp(6), live(6)), true)
})

test('a reader that skipped versions has still caught up', () => {
  assert.equal(settled(lamp(6), live(9)), true)
})

test('another life, or nothing more to come, lets the setting go', () => {
  assert.equal(settled(lamp(6), live(1, { runtime: 'r1', order: 4 })), true)
  assert.equal(settled(lamp(null), live(1, { runtime: 'r2', order: 3 })), true)
  assert.equal(settled(lamp(null), { version: 5, life, status: 'closed' }), true)
  assert.equal(settled(lamp(null), { version: null, life: null, status: 'absent' }), true)
})

test('a paused or broken observation keeps the setting until it comes back', () => {
  for (const status of ['paused', 'failed', 'connecting'] as const) assert.equal(settled(lamp(6), { version: 5, life, status }), false)
})

test('the field shows the last setting in flight; other fields and an empty list are untouched', () => {
  const view = { fields: [{ name: 'lamp', value: false }, { name: 'mode', value: 'auto' }] } as never
  assert.equal(overlay(view, []), view)
  const shown = overlay(view, [lamp(null, false), { ...lamp(null, true), id: 2 }]) as unknown as { fields: { name: string; value: unknown }[] }
  assert.deepEqual(shown.fields.map((field) => field.value), [true, 'auto'])
})
