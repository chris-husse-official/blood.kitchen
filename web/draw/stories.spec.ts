// Draws every story of a built Storybook, and keeps each picture that isn't the same as the committed one.
// It never fails for a different picture, only for a story that can't be drawn, or that
// doesn't look the same every time: src/tools/pictures.blood decides what it means.
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { join, normalize } from 'node:path'
import { expect, test, type Browser, type Page } from '@playwright/test'
import { samePixels } from './compare'

const folder = (name: string): string => {
  const value = process.env[name]
  if (!value) throw new Error(`${name} isn't set. Start this with: just pictures`)
  return value
}
const [storybook, pictures, drawn] = [folder('STORYBOOK'), folder('PICTURES'), folder('DRAWN')]
const index: { entries: Record<string, { id: string, type: string }> } = JSON.parse(readFileSync(join(storybook, 'index.json'), 'utf8'))

/** Answers from the built Storybook, without a server and so without a port. Nothing else can be reached. */
async function serve(page: Page): Promise<void> {
  await page.route('**/*', route => {
    const url = new URL(route.request().url())
    const file = join(storybook, normalize(decodeURIComponent(url.pathname)))
    if (url.host !== 'localhost') return route.abort()
    return existsSync(file) ? route.fulfill({ path: file }) : route.fulfill({ status: 404 })
  })
}

/** Waits until the story is there, has done what its `play` does, and has everything it loads. */
async function open(page: Page, id: string): Promise<void> {
  const errors: string[] = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`http://localhost/iframe.html?id=${id}&viewMode=story`)
  const outcome = await page.waitForFunction(() => {
    type Events = { last(event: 'storyFinished'): { status: string }[] | undefined, last(event: 'playFunctionThrewException'): { message: string }[] | undefined }
    const events = (window as { __STORYBOOK_ADDONS_CHANNEL__?: Events }).__STORYBOOK_ADDONS_CHANNEL__
    const finished = events?.last('storyFinished')?.[0]
    if (!finished && !document.body.matches('.sb-show-errordisplay, .sb-show-nopreview')) return false
    const failed = events?.last('playFunctionThrewException')?.[0] // Storybook calls such a story finished all the same
    if (failed) return { problem: failed.message }
    return { problem: finished?.status === 'success' ? null : document.querySelector('#error-message')?.textContent || 'no reason given' }
  })
  const { problem } = await outcome.jsonValue() as { problem: string | null }
  if (problem !== null) throw new Error(`${id} can't be shown: ${problem}`)
  expect(errors, `${id} has errors`).toEqual([])
  await page.waitForLoadState('networkidle')
  await page.evaluate(() => document.fonts.ready.then(() => {}))
}

/** Takes pictures until two in a row are the same. */
async function settled(take: () => Promise<Buffer>): Promise<Buffer> {
  let last = await take()
  for (let i = 0; i < 20; i++) {
    const next = await take()
    if (samePixels(last, next)) return next
    last = next
  }
  throw new Error('It never stops changing')
}

/** Draws the story once, on this page. */
async function draw(page: Page, id: string): Promise<Buffer> {
  await serve(page)
  await open(page, id)
  const component = page.locator('[data-picture]') // around everything but a page, see .storybook/preview.tsx
  const options = { animations: 'disabled', caret: 'hide', scale: 'css' } as const
  const isPage = await component.count() === 0
  return settled(() => isPage ? page.screenshot(options) : component.screenshot(options))
}

const TIMES = 10 // for a picture that is new or different

/** Draws it again and again, each time from the start. A picture that varies would fail somebody else's branch. */
async function staysTheSame(browser: Browser, id: string, first: Buffer): Promise<void> {
  for (let i = 1; i < TIMES; i++) {
    const context = await browser.newContext()
    const again = await draw(await context.newPage(), id)
    await context.close()
    if (!samePixels(first, again)) throw new Error(`${id} doesn't look the same every time: drawing ${i + 1} differs from the first`)
  }
}

for (const { id } of Object.values(index.entries).filter(entry => entry.type === 'story')) {
  test(id, async ({ page, browser }) => {
    const picture = await draw(page, id)
    const committed = join(pictures, `${id}.png`)
    if (existsSync(committed) && samePixels(readFileSync(committed), picture)) return
    test.setTimeout(TIMES * 60_000)
    await staysTheSame(browser, id, picture)
    writeFileSync(join(drawn, `${id}.png`), picture)
  })
}
