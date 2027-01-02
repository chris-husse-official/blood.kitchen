import { defineConfig } from '@playwright/test'

/** Uses the website of a real swarm (whole/*.spec.ts). src/tests/in_the_browser.blood starts both, with the pinned browser. */
export default defineConfig({
  testDir: './whole',
  testMatch: '*.spec.ts',
  workers: 1, // all tests of a file use the same swarm, one after the other
  reporter: 'line',
  timeout: 180_000, // the gates share a machine
  expect: { timeout: 60_000 },
  use: {
    baseURL: process.env.ADDRESS,
    viewport: { width: 1280, height: 800 },
    screenshot: 'only-on-failure',
    locale: 'en-GB',
    timezoneId: 'UTC',
    actionTimeout: 60_000,
    launchOptions: { executablePath: process.env.CHROMIUM, args: ['--disable-gpu', '--host-resolver-rules=MAP *.example 127.0.0.1'] },
  },
})
