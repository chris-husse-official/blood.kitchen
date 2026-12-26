// Finds what differs between two pictures.

export interface Pixels { width: number, height: number, data: Uint8ClampedArray }
/** A rectangle. `right` and `bottom` are the first pixels outside. */
export interface Area { left: number, top: number, right: number, bottom: number }

/** Areas that are closer share one outline, since their own ones would touch: each is 6 pixels around its area. */
const APART = 12

/** Every differing pixel, as pieces of rows from the top down. What only one of the pictures has is different. */
export function differingRuns(before: Pixels, after: Pixels): Area[] {
  const [width, height] = [Math.max(before.width, after.width), Math.max(before.height, after.height)]
  const has = ({ width, height }: Pixels, x: number, y: number) => x < width && y < height
  const differs = (x: number, y: number): boolean => {
    if (!has(before, x, y) || !has(after, x, y)) return true
    const [a, b] = [4 * (y * before.width + x), 4 * (y * after.width + x)]
    for (let channel = 0; channel < 4; channel++) if (before.data[a + channel] !== after.data[b + channel]) return true
    return false
  }
  const runs: Area[] = []
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (!differs(x, y)) continue
      const left = x
      while (x + 1 < width && differs(x + 1, y)) x++
      runs.push({ left, top: y, right: x + 1, bottom: y + 1 })
    }
  }
  return runs
}

/** The areas that these runs form together, at least 12 pixels apart. */
export function areasOf(runs: Area[]): Area[] {
  let growing: Area[] = []
  const above: Area[] = [] // too far up for any run that still comes
  for (const run of runs) {
    if (growing.some(area => area.bottom + APART <= run.top)) {
      above.push(...growing.filter(area => area.bottom + APART <= run.top))
      growing = growing.filter(area => area.bottom + APART > run.top)
    }
    growing = joined(growing, run)
  }
  return above.reduce(joined, growing) // one that grew to the side can have come close to one above
}

/** These areas and one more, which takes in all that are close to it. */
function joined(areas: Area[], area: Area): Area[] {
  for (;;) {
    const near = areas.filter(other => close(other, area))
    if (!near.length) return [...areas, area]
    areas = areas.filter(other => !near.includes(other))
    area = near.reduce((one, other) => ({
      left: Math.min(one.left, other.left), top: Math.min(one.top, other.top),
      right: Math.max(one.right, other.right), bottom: Math.max(one.bottom, other.bottom),
    }), area)
  }
}

const close = (a: Area, b: Area): boolean =>
  Math.max(a.left, b.left) - Math.min(a.right, b.right) < APART && Math.max(a.top, b.top) - Math.min(a.bottom, b.bottom) < APART
