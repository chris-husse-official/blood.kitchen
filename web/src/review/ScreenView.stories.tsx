import type { Meta, StoryObj } from '@storybook/react-vite'
import { ScreenView } from './ScreenView'
import { firstRound, secondRound, source } from './made-up'

const nothing = () => {}
const meta: Meta<typeof ScreenView> = {
  title: 'Screen view',
  component: ScreenView,
  args: { source: source(firstRound), openInGroup: 0, text: '', onText: nothing, onAnswer: nothing, onApproveGroup: nothing, onTakeBack: nothing },
  decorators: [Story => <div style={{ display: 'flex', flexDirection: 'column', width: 990 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof ScreenView>

export const OpenGroup: Story = { args: { screen: firstRound.screens[1]!, openInGroup: 3 } }
export const SinceYourComment: Story = {
  args: { screen: secondRound.screens[0]! },
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(canvas.getByRole('button', { name: 'Since your comment' }))
    await canvas.findByRole('img', { name: 'What differs' })
  },
}
