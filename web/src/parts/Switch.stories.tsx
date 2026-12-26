import type { Meta, StoryObj } from '@storybook/react-vite'
import { Switch } from './Switch'

const meta: Meta<typeof Switch> = { title: 'Switch', component: Switch, args: { onChange: () => {} } }
export default meta
type Story = StoryObj<typeof Switch>

const two = [{ value: 'both', label: 'Side by side' }, { value: 'differs', label: 'What differs' }]

export const First: Story = { args: { options: two, value: 'both' } }
export const Second: Story = { args: { options: two, value: 'differs' } }
export const Three: Story = { args: { options: [...two, { value: 'since', label: 'Since your comment' }], value: 'since' } }
