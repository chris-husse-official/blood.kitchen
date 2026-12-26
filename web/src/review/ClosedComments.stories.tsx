import type { Meta, StoryObj } from '@storybook/react-vite'
import { ClosedComments } from './ClosedComments'
import { commented, secondRound, source } from './made-up'

const nothing = () => {}
const meta: Meta<typeof ClosedComments> = {
  title: 'Closed comments',
  component: ClosedComments,
  args: { closed: secondRound.closed, source: source(secondRound), drafts: {}, onText: nothing, onReopen: nothing, onTakeBack: nothing },
  decorators: [Story => <div style={{ width: 990 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof ClosedComments>

export const Closed: Story = {}
export const Reopened: Story = {
  args: { closed: [{ ...secondRound.closed[0]!, answer: commented('A little lighter is fine, I can still read it.') }, secondRound.closed[1]!] },
}
