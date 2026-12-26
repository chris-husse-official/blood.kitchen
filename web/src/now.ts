let fixed: Date | null = null

/** The time for everything that is shown. Nothing else asks the clock, so that a story can stop it. */
export function now(): Date {
  return fixed ? new Date(fixed) : new Date()
}

/** Fixes the time, or lets it run again with `null`. */
export function setNow(time: Date | null): void {
  fixed = time
}
