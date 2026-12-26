import type { Meta, StoryObj } from '@storybook/react-vite'
import { ReviewPage } from './ReviewPage'
import { answered, approved, commented, firstRound, secondRound, source } from './made-up'

const meta: Meta<typeof ReviewPage> = {
  title: 'Review page',
  component: ReviewPage,
  parameters: { page: true },
  args: { source: source(firstRound) },
  // what was typed in one story isn't there in the next. The storage is shared with a real review, whose texts stay
  beforeEach: () => {
    for (const key of Object.keys(localStorage)) if (key.startsWith(`review:${firstRound.branch}:`)) localStorage.removeItem(key)
  },
}
export default meta
type Story = StoryObj<typeof ReviewPage>

/** Opens a screen of the list. */
const opened = (title: RegExp): Story['play'] => async ({ canvas, userEvent }) => {
  await userEvent.click(await canvas.findByRole('button', { name: title }))
}

export const OpenRound: Story = { play: opened(/Channel open/) }
export const Unexpected: Story = {}
export const New: Story = { play: opened(/Paused/) }
export const Removed: Story = { play: opened(/Compact/) }
export const WhatDiffers: Story = {
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole('button', { name: 'What differs' }))
    await canvas.findByRole('img', { name: 'What differs' })
  },
}
export const EverythingAnswered: Story = {
  args: {
    source: source(answered(firstRound, {
      'frame--channel-open': approved, 'progress--paused': approved, 'sidebar--compact': approved,
      'sidebar--empty': commented('Why is this brown? It has to be green like everywhere else.'),
    })),
  },
}
export const SecondRound: Story = { args: { source: source(secondRound) } }
export const SavingFailed: Story = {
  args: { source: source(firstRound, { answer: async () => { throw new Error('no connection') } }) },
  play: async ({ canvas, userEvent }) => {
    await userEvent.type(await canvas.findByPlaceholderText('Comment…'), 'Why is this brown?{Enter}')
    await canvas.findByRole('alert')
  },
}
export const Done: Story = { args: { source: source({ ...firstRound, finished: true }) } }
