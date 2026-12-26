import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { Button } from './Button'

test('a click is reported, unless the button is disabled', async () => {
  const onClick = vi.fn()
  const { rerender } = render(<Button onClick={onClick}>Approve</Button>)
  await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
  expect(onClick).toHaveBeenCalledTimes(1)
  rerender(<Button onClick={onClick} disabled>Approve</Button>)
  await userEvent.click(screen.getByRole('button', { name: 'Approve' }))
  expect(onClick).toHaveBeenCalledTimes(1)
})
