import type { Meta, StoryObj } from '@storybook/react-vite'
import { Button } from './Button'

const meta: Meta<typeof Button> = { title: 'Button', component: Button, args: { onClick: () => {} } }
export default meta
type Story = StoryObj<typeof Button>

export const Main: Story = { args: { kind: 'main', children: 'Approve' } }
export const Plain: Story = { args: { children: 'Comment on the whole group' } }
export const MainDisabled: Story = { args: { kind: 'main', disabled: true, children: 'Done' } }
export const PlainDisabled: Story = { args: { disabled: true, children: 'Approve all open (0)' } }
