import type { Meta, StoryObj } from '@storybook/react-vite'
import { Picture } from './Picture'
import screen from './screen.svg'

const meta: Meta<typeof Picture> = { title: 'Picture', component: Picture, args: { src: screen, alt: 'After' } }
export default meta
type Story = StoryObj<typeof Picture>

export const Small: Story = { decorators: [Story => <div style={{ width: 400 }}><Story /></div>] }
/** It covers the whole window, so it's drawn like a page. */
export const Enlarged: Story = {
  parameters: { page: true },
  decorators: Small.decorators,
  play: async ({ canvas, userEvent }) => { await userEvent.click(canvas.getByRole('button')) },
}
