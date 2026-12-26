import { PNG } from 'pngjs'

/** Whether two PNGs show exactly the same, however they are compressed. Any other byte of any pixel counts. */
export function samePixels(a: Buffer, b: Buffer): boolean {
  if (a.equals(b)) return true
  const [one, other] = [PNG.sync.read(a), PNG.sync.read(b)]
  return one.width === other.width && one.height === other.height && one.data.equals(other.data)
}
