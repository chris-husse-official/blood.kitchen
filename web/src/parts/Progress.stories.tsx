import type { Meta, StoryObj } from '@storybook/react-vite'
import { Progress } from './Progress'

const meta: Meta<typeof Progress> = {
  title: 'Progress',
  component: Progress,
  decorators: [Story => <div style={{ width: 240 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Progress>

export const NothingDone: Story = { args: { done: 0, total: 4 } }
export const HalfDone: Story = { args: { done: 2, total: 4 } }
export const AllDone: Story = { args: { done: 4, total: 4 } }
