import type { Meta, StoryObj } from '@storybook/react-vite'
import { TextField } from './TextField'

const meta: Meta<typeof TextField> = {
  title: 'Text field',
  component: TextField,
  args: { value: '', placeholder: 'Comment…', onChange: () => {} },
  decorators: [Story => <div style={{ width: 420 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof TextField>

export const Empty: Story = {}
export const Filled: Story = { args: { value: 'The button is too dark now.' } }
export const SeveralLines: Story = { args: { value: 'The button is too dark now.\nTake the green of the sidebar, and keep the text white so that it can still be read.' } }
export const Disabled: Story = { args: { value: 'The button is too dark now.', disabled: true } }
