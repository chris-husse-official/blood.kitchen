import { defineConfig } from '@playwright/test'
import { SWITCHES } from './draw/browser'

/** Draws the stories (draw/stories.spec.ts). `./tools.sh website pictures` starts it, with the pinned browser. */
export default defineConfig({
  testDir: './draw',
  testMatch: '*.spec.ts',
  fullyParallel: true,
  reporter: 'line',
  timeout: 60_000, // the gates share a machine
  use: {
    viewport: { width: 1280, height: 800 },
    deviceScaleFactor: 1,
    locale: 'en-GB',
    timezoneId: 'UTC',
    launchOptions: {
      executablePath: process.env.CHROMIUM,
      args: SWITCHES,
    },
  },
})
