// Data for the stories and tests. None of it is real.
import accent from '../parts/screen.svg'
import brown from './screen-brown.svg'
import dark from './screen-dark.svg'
import type { Answer, Review, ReviewSource, Screen } from './api'

const pictures: Record<string, string> = { accent, brown, dark }

export const approved: Answer = { answer: 'approved', comment: '', group: null }
export const commented = (comment: string, group: string | null = null): Answer => ({ answer: 'commented', comment, group })

function made(story: string, title: string, more: Partial<Screen> = {}): Screen {
  return {
    story, title, before: 'accent', after: 'dark', bucket: 'expected', reason: 'The button is a darker green, as the branch wants it.',
    group: null, earlier: null, answer: null, ...more,
  }
}

const cause = 'Accent colour changed'

export const firstRound: Review = {
  branch: 'feature/accent-colour',
  round: 1,
  finished: false,
  screens: [
    made('button--primary', 'Button › Primary', { group: cause, answer: approved }),
    made('frame--channel-open', 'Frame › Channel open', { group: cause }),
    made('frame--thread-open', 'Frame › Thread open', { group: cause, answer: commented('The button is too dark next to the thread.') }),
    made('progress--paused', 'Progress › Paused', { before: null, reason: 'A new story: the branch lets a run be paused.' }),
    made('sidebar--compact', 'Sidebar › Compact', { after: null, reason: 'The branch removes the compact sidebar.' }),
    made('sidebar--empty', 'Sidebar › Empty', {
      after: 'brown', bucket: 'unexpected', group: 'No reason found',
      reason: 'The button in the header is brown now. Nothing on the branch asks for it, and no other screen with this button has changed.',
    }),
  ],
  closed: [],
}

export const secondRound: Review = {
  ...firstRound,
  round: 2,
  screens: [
    made('sidebar--empty', 'Sidebar › Empty', {
      reason: 'The button in the header is green again, in the darker green of the branch.',
      earlier: { comment: 'Why is this brown? It has to be green like everywhere else.', picture: 'brown' },
    }),
  ],
  closed: [
    {
      screens: [{ story: 'frame--thread-open', before: 'accent', after: 'dark' }, { story: 'frame--channel-open', before: 'accent', after: 'dark' }],
      comment: 'The button is too dark next to the thread.',
      outcome: 'Nothing was changed: it is the same green as every other button, and a lighter one would be hard to read.',
      answer: null,
    },
    {
      screens: [{ story: 'progress--paused', before: null, after: null }],
      comment: 'Is this story needed?',
      outcome: 'No, it was removed.',
      answer: null,
    },
  ],
}

/** This review, with these answers by story. */
export function answered(review: Review, answers: Record<string, Answer>): Review {
  return { ...review, screens: review.screens.map(screen => ({ ...screen, answer: answers[screen.story] ?? screen.answer })) }
}

/** A review with nothing behind it: every answer is accepted and forgotten. */
export function source(review: Review, more: Partial<ReviewSource> = {}): ReviewSource {
  return {
    load: async () => review,
    answer: async () => {},
    done: async () => null,
    picture: name => pictures[name] ?? name,
    story: id => `#${id}`,
    ...more,
  }
}
