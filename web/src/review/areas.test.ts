import { expect, test } from 'vitest'
import { areasOf, differingRuns, type Area, type Pixels } from './areas'

/** A black picture with some white rectangles. */
function picture(width: number, height: number, ...white: Area[]): Pixels {
  const data = new Uint8ClampedArray(width * height * 4)
  for (let i = 3; i < data.length; i += 4) data[i] = 255
  for (const { left, top, right, bottom } of white) {
    for (let y = top; y < bottom; y++) data.fill(255, 4 * (y * width + left), 4 * (y * width + right))
  }
  return { width, height, data }
}
const area = (left: number, top: number, right: number, bottom: number): Area => ({ left, top, right, bottom })
const areas = (a: Pixels, b: Pixels) => areasOf(differingRuns(a, b)).sort((one, other) => one.top - other.top || one.left - other.left)

test('one pixel with 1 more in one channel is found', () => {
  const [before, after] = [picture(50, 40), picture(50, 40)]
  after.data[4 * (7 * 50 + 20) + 2]! += 1
  expect(differingRuns(before, after)).toEqual([area(20, 7, 21, 8)])
})

test('the same pictures have no difference', () => {
  expect(differingRuns(picture(9, 9, area(1, 1, 3, 3)), picture(9, 9, area(1, 1, 3, 3)))).toEqual([])
})

test('what only one of them has is different', () => {
  expect(areas(picture(30, 10), picture(20, 14))).toEqual([area(0, 0, 30, 14)])
  expect(differingRuns(picture(30, 2), picture(20, 2))).toEqual([area(20, 0, 30, 1), area(20, 1, 30, 2)])
})

test('areas less than 12 pixels apart are one', () => {
  const blank = picture(100, 100)
  expect(areas(blank, picture(100, 100, area(10, 10, 20, 20), area(31, 10, 40, 20)))).toEqual([area(10, 10, 40, 20)])
  expect(areas(blank, picture(100, 100, area(10, 10, 20, 20), area(32, 10, 40, 20)))).toHaveLength(2)
  expect(areas(blank, picture(100, 100, area(10, 10, 20, 20), area(10, 31, 20, 40)))).toEqual([area(10, 10, 20, 40)])
  expect(areas(blank, picture(100, 100, area(10, 10, 20, 20), area(10, 32, 20, 40)))).toHaveLength(2)
})

test('an area that grows takes in one that ended further up', () => {
  // the bar at the bottom joins the tall one on the left, which stands next to the small one at the top
  const after = picture(100, 100, area(0, 0, 4, 60), area(30, 0, 34, 4), area(0, 60, 60, 64))
  expect(areas(picture(100, 100), after)).toEqual([area(0, 0, 60, 64)])
})
