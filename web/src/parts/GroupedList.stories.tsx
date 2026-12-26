import type { Meta, StoryObj } from '@storybook/react-vite'
import { GroupedList, type Section } from './GroupedList'

const meta: Meta<typeof GroupedList> = {
  title: 'Grouped list',
  component: GroupedList,
  args: { current: null, onOpen: () => {} },
  decorators: [Story => <div style={{ width: 280 }}><Story /></div>],
}
export default meta
type Story = StoryObj<typeof GroupedList>

const unexpected: Section = {
  title: 'Unexpected', tone: 'warning', groups: [{ title: 'No reason found', items: [{ id: 'sidebar--empty', label: 'Sidebar › Empty', mark: '❗' }] }],
}
const expected: Section = {
  title: 'Expected', groups: [
    { title: 'Accent colour changed', items: [
      { id: 'button--main', label: 'Button › Main', mark: '✅' },
      { id: 'frame--channel', label: 'Frame › Channel open', mark: '○' },
      { id: 'frame--thread', label: 'Frame › Thread open', mark: '💬' },
    ] },
    { title: null, items: [{ id: 'progress--half', label: 'Progress › Half done', mark: '○' }] },
  ],
}

export const Sections: Story = { args: { sections: [unexpected, expected] } }
export const OneOpened: Story = { args: { sections: [unexpected, expected], current: 'frame--channel' } }
export const WithoutGroupTitles: Story = { args: { sections: [{ title: 'Expected', groups: expected.groups.slice(1) }] } }
export const LongNames: Story = {
  args: { sections: [{ title: 'Expected', groups: [{ title: 'The space between the entries of the sidebar changed', items: [
    { id: 'long', label: 'Grouped list › A name that is too long for one line of the list', mark: '○' },
  ] }] }] },
}
