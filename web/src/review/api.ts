// What the review page gets and saves, all of it through a ReviewSource. The types are those of src/tools/reviews.blood.

/** The pictures of a story, by name. Without `before` it's new, without `after` it was removed. */
export interface Pair { story: string, before: string | null, after: string | null }

export interface Answer {
  answer: 'approved' | 'commented'
  comment: string
  /** the group that a comment is about, or null when it's about one screen */
  group: string | null
}

export interface Screen extends Pair {
  title: string
  bucket: 'expected' | 'unexpected'
  reason: string
  /** the cause it shares with other screens */
  group: string | null
  /** the owner's comment from an earlier round, and the picture it was about */
  earlier: { comment: string, picture: string | null } | null
  answer: Answer | null
}

/** A comment from the last round whose screens aren't shown again. */
export interface Closed { screens: Pair[], comment: string, outcome: string, answer: Answer | null }

export interface Review { branch: string, round: number, finished: boolean, screens: Screen[], closed: Closed[] }

export interface ReviewSource {
  load(): Promise<Review>
  /** Saves an answer for all these screens, or takes theirs back with `null`. Throws Outdated when they have changed, and Over when the round is done. */
  answer(screens: Pair[], answer: Answer | null): Promise<void>
  /** Ends the round. Otherwise it returns the screens that are still open. */
  done(): Promise<{ open: string[] } | null>
  /** the address of a picture */
  picture(name: string): string
  /** the address of a live story */
  story(id: string): string
}

/** The answer is for pictures that the round doesn't show any more. */
export class Outdated extends Error {}

/** The round is done, so its answers can't be changed any more. */
export class Over extends Error {}

/** The server of src/tools/review_server.blood, which also delivers this page. */
export function serverSource(): ReviewSource {
  const ask = (method: string, path: string, body?: unknown): Promise<Response> => fetch(path, {
    method,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(10_000), // a broken tunnel can swallow a request without an error
  })
  const failed = (response: Response) => new Error(`The server answered with ${response.status}`)
  return {
    async load() {
      const response = await ask('GET', '/api/review')
      if (!response.ok) throw failed(response)
      return await response.json() as Review
    },
    async answer(screens, answer) {
      const pairs = screens.map(({ story, before, after }) => ({ story, before, after }))
      const response = await ask('PUT', '/api/answers', { screens: pairs, answer })
      if (response.status === 409) throw (await response.json() as { done: boolean }).done ? new Over() : new Outdated()
      if (!response.ok) throw failed(response)
    },
    async done() {
      const response = await ask('POST', '/api/done')
      if (response.status === 409) return await response.json() as { open: string[] }
      if (!response.ok) throw failed(response)
      return null
    },
    picture: name => `/pictures/${name}.png`,
    story: id => `/storybook/?path=/story/${encodeURIComponent(id)}`,
  }
}
