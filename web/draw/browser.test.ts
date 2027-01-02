// @vitest-environment node
import { readFileSync } from 'node:fs'
import { expect, test } from 'vitest'
import { OFF_IN_PLAYWRIGHT } from './browser'

test('the browser for the pictures also runs without what this version of Playwright turns off', () => {
  const its = readFileSync(new URL('../node_modules/playwright-core/lib/coreBundle.js', import.meta.url), 'utf8')
  const list = /\bdisabledFeatures = \[([^\]]*)\]/.exec(its)?.[1] ?? ''
  expect([...list.replace(/\/\/.*/g, '').matchAll(/"(\w+)"/g)].map(([, name]) => name)).toEqual(OFF_IN_PLAYWRIGHT)
})
