import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test } from 'vitest'
import { Picture } from './Picture'

test('a click enlarges it, and Escape closes it', async () => {
  render(<Picture src="after.png" alt="After" />)
  expect(screen.queryByRole('dialog')).toBeNull()
  await userEvent.click(screen.getByRole('button', { name: 'Enlarge: After' }))
  expect(screen.getByRole('dialog').querySelector('img')?.getAttribute('src')).toBe('after.png')
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).toBeNull()
})

test('a click closes it too', async () => {
  render(<Picture src="after.png" alt="After" />)
  await userEvent.click(screen.getByRole('button', { name: 'Enlarge: After' }))
  await userEvent.click(screen.getByRole('dialog'))
  expect(screen.queryByRole('dialog')).toBeNull()
})
