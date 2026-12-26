import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { Switch } from './Switch'

const options = [{ value: 'both', label: 'Side by side' }, { value: 'differs', label: 'What differs' }]

test('the chosen value is reported', async () => {
  const onChange = vi.fn()
  render(<Switch options={options} value="both" onChange={onChange} />)
  await userEvent.click(screen.getByRole('button', { name: 'What differs' }))
  expect(onChange.mock.calls).toEqual([['differs']])
})

test('only the current value is pressed', () => {
  render(<Switch options={options} value="both" onChange={() => {}} />)
  expect(screen.getAllByRole('button', { pressed: true }).map(b => b.textContent)).toEqual(['Side by side'])
})
