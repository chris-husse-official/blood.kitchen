import { createEvent, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { TextField } from './TextField'

test('Enter is reported and Shift+Enter starts a new line', async () => {
  const onEnter = vi.fn()
  const onChange = vi.fn()
  render(<TextField value="too dark" onChange={onChange} onEnter={onEnter} placeholder="Comment…" />)
  const field = screen.getByPlaceholderText('Comment…')
  await userEvent.type(field, '{Shift>}{Enter}{/Shift}')
  expect(onEnter).not.toHaveBeenCalled()
  expect(onChange).toHaveBeenLastCalledWith('too dark\n')
  onChange.mockClear()
  await userEvent.type(field, '{Enter}')
  expect(onEnter).toHaveBeenCalledTimes(1)
  expect(onChange).not.toHaveBeenCalled()
})

test('an Enter that only picks a word of an input method is not reported', () => {
  const onEnter = vi.fn()
  render(<TextField value="" onChange={() => {}} onEnter={onEnter} placeholder="Comment…" />)
  const field = screen.getByPlaceholderText('Comment…')
  fireEvent(field, createEvent.keyDown(field, { key: 'Enter', isComposing: true }))
  expect(onEnter).not.toHaveBeenCalled()
})

test('holding Enter down is reported once', () => {
  const onEnter = vi.fn()
  render(<TextField value="" onChange={() => {}} onEnter={onEnter} placeholder="Comment…" />)
  const field = screen.getByPlaceholderText('Comment…')
  fireEvent.keyDown(field, { key: 'Enter' })
  fireEvent.keyDown(field, { key: 'Enter', repeat: true })
  expect(onEnter).toHaveBeenCalledTimes(1)
})
