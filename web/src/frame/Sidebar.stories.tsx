import type { Meta, StoryObj } from '@storybook/react-vite'
import { Sidebar } from './Sidebar'
import { channels, employees } from './made-up'

const meta: Meta<typeof Sidebar> = {
  title: 'Sidebar',
  component: Sidebar,
  args: { swarm: 'demo', activity: 0, channels, employees, current: 'activity' },
  decorators: [Story => <div style={{ height: 560 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof Sidebar>

export const NothingNew: Story = { args: { channels: channels.map(channel => ({ ...channel, unread: 0 })) } }
export const SomethingNew: Story = { args: { activity: 3 } }
export const ChannelOpen: Story = { args: { current: '#general' } }
export const EmployeeOpen: Story = { args: { current: '@Ada' } }
export const Empty: Story = { args: { channels: [], employees: [], current: 'board' } }
