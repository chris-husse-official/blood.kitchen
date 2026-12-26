import type { Preview } from '@storybook/react-vite'
import '../src/look'
import { setNow } from '../src/now'

setNow(new Date('2026-01-05T10:00:00Z'))

const preview: Preview = {
  parameters: { layout: 'fullscreen' },
  decorators: [
    // a page fills the window. Anything else is drawn as large as it is, with a margin
    (Story, { parameters }) => parameters.page
      ? <Story />
      : <div data-picture style={{ width: 'max-content', padding: 16, background: 'var(--bg)' }}><Story /></div>,
  ],
}
export default preview
