import { afterEach, expect, test, vi } from 'vitest'
import { Outdated, Over, serverSource } from './api'
import { firstRound } from './made-up'

afterEach(() => vi.unstubAllGlobals())

function server(status: number, content: unknown) {
  const fetch = vi.fn<(path: string, options: RequestInit) => Promise<Response>>(async () => new Response(JSON.stringify(content), { status }))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

test('an answer names the pictures it is for, and nothing else of the screen', async () => {
  const fetch = server(200, {})
  const screen = firstRound.screens[0]!
  const answer = { answer: 'approved', comment: '', group: null } as const
  await serverSource().answer([screen], answer)
  const [path, options] = fetch.mock.calls[0]!
  expect([options.method, path]).toEqual(['PUT', '/api/answers'])
  expect(JSON.parse(options.body as string)).toEqual({ screens: [{ story: screen.story, before: screen.before, after: screen.after }], answer })
})

test('a 409 means that the round is done, or that the pictures have changed', async () => {
  server(409, { error: 'too late', done: true })
  await expect(serverSource().answer([], null)).rejects.toBeInstanceOf(Over)
  server(409, { error: 'other pictures', done: false })
  await expect(serverSource().answer([], null)).rejects.toBeInstanceOf(Outdated)
  server(500, {})
  await expect(serverSource().answer([], null)).rejects.not.toBeInstanceOf(Outdated)
})

test('done returns what is still open', async () => {
  server(409, { open: ['button--main'] })
  expect(await serverSource().done()).toEqual({ open: ['button--main'] })
  server(200, { open: [] })
  expect(await serverSource().done()).toBeNull()
  server(500, {})
  await expect(serverSource().done()).rejects.toThrow('500')
})

test('a review that is not there is an error', async () => {
  server(404, { error: 'There is nothing here' })
  await expect(serverSource().load()).rejects.toThrow('404')
})
