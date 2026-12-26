import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { SidePane } from './SidePane'

test('its button closes it', async () => {
  const onClose = vi.fn()
  render(<SidePane title="Thread" onClose={onClose}>…</SidePane>)
  await userEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(onClose).toHaveBeenCalledTimes(1)
})
