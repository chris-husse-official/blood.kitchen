import type { Meta, StoryObj } from '@storybook/react-vite'
import { ScreenList } from './ScreenList'
import { firstRound, secondRound } from './made-up'

const meta: Meta<typeof ScreenList> = {
  title: 'Screen list',
  component: ScreenList,
  args: { onOpen: () => {} },
  decorators: [Story => <div style={{ display: 'grid', width: 290 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof ScreenList>

export const FirstRound: Story = { args: { review: firstRound, current: 'sidebar--empty' } }
export const ClosedCommentsOpen: Story = { args: { review: secondRound, current: null } }
