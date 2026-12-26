import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import { Progress } from './Progress'

test('it says how many are done', () => {
  render(<Progress done={2} total={4} />)
  expect(screen.getByText('2 of 4')).toBeTruthy()
  expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('2')
})
