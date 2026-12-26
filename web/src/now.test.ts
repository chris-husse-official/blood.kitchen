import { afterEach, expect, test } from 'vitest'
import { now, setNow } from './now'

afterEach(() => setNow(null))

test('the time stands still once it is fixed, and runs again afterwards', () => {
  setNow(new Date('2026-01-05T10:00:00Z'))
  expect(now().toISOString()).toBe('2026-01-05T10:00:00.000Z')
  now().setFullYear(1999) // whoever changes the answer doesn't change the time
  expect(now().getUTCFullYear()).toBe(2026)
  setNow(null)
  expect(now().getTime()).toBeGreaterThan(new Date('2026-01-05T10:00:00Z').getTime())
})
