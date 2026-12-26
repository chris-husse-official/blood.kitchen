import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { GroupedList } from './GroupedList'

const sections = [
  { title: 'Unexpected', tone: 'warning' as const, groups: [{ title: null, items: [{ id: 'a', label: 'Sidebar › Empty', mark: '❗' }] }] },
  { title: 'Expected', groups: [{ title: 'Accent colour changed', items: [
    { id: 'b', label: 'Button › Main', mark: '✅' }, { id: 'c', label: 'Frame › Open', mark: '○' },
  ] }] },
]

test('a group without a title has no heading', () => {
  render(<GroupedList sections={sections} current={null} onOpen={() => {}} />)
  const [unexpected, expected] = screen.getAllByRole('region')
  expect(within(unexpected!).getAllByRole('heading').map(h => h.textContent)).toEqual(['Unexpected · 1'])
  expect(within(unexpected!).getByRole('button').textContent).toContain('Sidebar › Empty')
  expect(within(expected!).getAllByRole('heading').map(h => h.textContent)).toEqual(['Expected · 2', 'Accent colour changed'])
})

test('a click opens an item, and the current one is marked', async () => {
  const onOpen = vi.fn()
  render(<GroupedList sections={sections} current="c" onOpen={onOpen} />)
  await userEvent.click(screen.getByRole('button', { name: /Button › Main/ }))
  expect(onOpen.mock.calls).toEqual([['b']])
  expect(screen.getByRole('button', { current: true }).textContent).toContain('Frame › Open')
})
