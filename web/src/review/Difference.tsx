import { useEffect, useState } from 'react'
import { Picture } from '../parts/Picture'
import { areasOf, differingRuns } from './areas'
import './Review.css'

const BRIGHTNESS = 0.25
const OUTLINE = 2
/** how far the outline reaches around its area */
const AROUND = 6

/** The picture `after`, dimmed, with every pixel marked that isn't the same in `before`, and an outline around each such area. */
export function Difference({ before, after }: { before: string, after: string }) {
  const [drawn, setDrawn] = useState<{ of: string, src: string | null } | null>(null)
  const of = `${before} ${after}`
  useEffect(() => {
    let over = false
    const show = (src: string | null) => { if (!over) setDrawn({ of, src }) }
    draw(before, after).then(show, () => show(null))
    return () => { over = true }
  }, [before, after, of])
  return (
    <figure className="difference">
      <figcaption>What differs</figcaption>
      {drawn?.of !== of ? <p className="missing">Comparing…</p>
        : drawn.src === null ? <p className="missing">The pictures can't be compared.</p>
          : <Picture src={drawn.src} alt="What differs" />}
    </figure>
  )
}

async function draw(before: string, after: string): Promise<string> {
  const [one, other] = await Promise.all([pixels(before), pixels(after)])
  const runs = differingRuns(one, other)
  const [width, height] = [Math.max(one.width, other.width), Math.max(one.height, other.height)]
  const context = canvas(width, height)
  const dimmed = new ImageData(new Uint8ClampedArray(other.data), other.width)
  for (let i = 0; i < dimmed.data.length; i++) if (i % 4 !== 3) dimmed.data[i]! *= BRIGHTNESS
  context.putImageData(dimmed, 0, 0)
  context.fillStyle = context.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue('--difference')
  for (const { left, top, right } of runs) context.fillRect(left, top, right - left, 1)
  context.lineWidth = OUTLINE
  for (const area of areasOf(runs)) {
    // the line lies inside this rectangle, and all of it inside the picture
    const [left, top] = [Math.max(area.left - AROUND, 0), Math.max(area.top - AROUND, 0)]
    const [right, bottom] = [Math.min(area.right + AROUND, width), Math.min(area.bottom + AROUND, height)]
    context.strokeRect(left + OUTLINE / 2, top + OUTLINE / 2, right - left - OUTLINE, bottom - top - OUTLINE)
  }
  return context.canvas.toDataURL()
}

async function pixels(src: string): Promise<ImageData> {
  const image = new Image()
  await new Promise((resolve, reject) => {
    image.onload = resolve
    image.onerror = reject
    image.src = src
  })
  const context = canvas(image.naturalWidth, image.naturalHeight)
  context.drawImage(image, 0, 0)
  return context.getImageData(0, 0, image.naturalWidth, image.naturalHeight)
}

function canvas(width: number, height: number): CanvasRenderingContext2D {
  const context = Object.assign(document.createElement('canvas'), { width, height }).getContext('2d')
  if (!context) throw new Error('This browser has no canvas')
  return context
}
