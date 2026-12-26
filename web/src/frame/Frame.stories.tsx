import type { Meta, StoryObj } from '@storybook/react-vite'
import { Frame } from './Frame'
import { SidePane } from './SidePane'
import { Sidebar } from './Sidebar'
import { channels, employees } from './made-up'

const meta: Meta<typeof Frame> = {
  title: 'Frame',
  component: Frame,
  parameters: { page: true },
  args: {
    sidebar: <Sidebar swarm="demo" activity={3} channels={channels} employees={employees} current="#general" />,
    children: <>
      <header className="pane-head"><div className="title">general</div></header>
      <div className="pane-body">The page is here.</div>
    </>,
  },
}
export default meta
type Story = StoryObj<typeof Frame>

export const ChannelOpen: Story = {}
export const ThreadOpen: Story = { args: { side: <SidePane title="Thread" onClose={() => {}}>What was opened is here.</SidePane> } }
