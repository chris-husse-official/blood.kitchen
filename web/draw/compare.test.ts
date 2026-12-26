// @vitest-environment node
import { PNG } from 'pngjs'
import { expect, test } from 'vitest'
import { samePixels } from './compare'

/** A grey picture, with what `change` does to its bytes. */
function picture({ width = 8, height = 4, deflateLevel = 9, change }: {
  width?: number, height?: number, deflateLevel?: number, change?: (rgba: Buffer) => void
} = {}): Buffer {
  const png = new PNG({ width, height })
  png.data.fill(200)
  change?.(png.data)
  return PNG.sync.write(png, { deflateLevel })
}

test.each([['red', 0], ['green', 1], ['blue', 2], ['opacity', 3]])('one pixel with 1 more %s is different', (_, channel) => {
  const pixel = 4 * 13
  expect(samePixels(picture(), picture({ change: rgba => { rgba[pixel + channel]! += 1 } }))).toBe(false)
})

test('the same pixels with another compression are the same', () => {
  const [small, large] = [picture({ deflateLevel: 9 }), picture({ deflateLevel: 0 })]
  expect(small.equals(large)).toBe(false)
  expect(samePixels(small, large)).toBe(true)
})

test('another size is different, even with as many pixels', () => {
  expect(samePixels(picture(), picture({ width: 4, height: 8 }))).toBe(false)
  expect(samePixels(picture(), picture({ height: 5 }))).toBe(false)
})
