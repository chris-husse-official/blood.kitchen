import type { Meta, StoryObj } from '@storybook/react-vite'
import { Difference } from './Difference'
import { source, firstRound } from './made-up'

const { picture } = source(firstRound)
const meta: Meta<typeof Difference> = { title: 'Difference', component: Difference }
export default meta
type Story = StoryObj<typeof Difference>

/** The button, and a single pixel that is one level brighter. */
export const ButtonAndOnePixel: Story = {
  args: { before: picture('accent'), after: picture('brown') },
  play: async ({ canvas }) => { await canvas.findByRole('img') },
}
