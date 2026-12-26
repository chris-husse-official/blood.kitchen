import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { Sidebar } from './Sidebar'

const channels = [{ name: 'general', unread: 0 }, { name: 'reviews', unread: 3 }]
const employees = [{ name: 'Ada', working: true }]

test('it lists Activity, the board, the workflow, the channels and the employees, in this order', () => {
  render(<Sidebar swarm="demo" activity={2} channels={channels} employees={employees} current="activity" />)
  const entries = [...screen.getByRole('navigation').querySelectorAll('button, h2')]
  expect(entries.map(e => e.textContent)).toEqual(
    ['Activity2', 'Board', 'Workflow', 'Channels', '#general', '#reviews3', 'Employees', 'Ada'])
})

test('it names the swarm, counts what is new, and marks where you are', () => {
  render(<Sidebar swarm="demo" activity={2} channels={channels} employees={employees} current="#general" />)
  expect(screen.getByText('demo')).toBeTruthy()
  expect(screen.getAllByLabelText(/unread|new/).map(c => c.textContent)).toEqual(['2', '3'])
  expect(screen.getByRole('button', { current: 'page' }).textContent).toContain('general')
})
