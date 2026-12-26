import { useEffect, useState } from 'react'
import './Picture.css'

/** A picture that a click enlarges to the whole window. Escape or another click closes it. */
export function Picture({ src, alt }: { src: string, alt: string }) {
  const [large, setLarge] = useState(false)
  useEffect(() => {
    if (!large) return
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') setLarge(false) }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [large])
  return (
    <>
      <button type="button" className="picture" aria-label={`Enlarge: ${alt}`} onClick={() => setLarge(true)}><img src={src} alt={alt} /></button>
      {large && <div className="picture-large" role="dialog" aria-modal="true" aria-label={alt} onClick={() => setLarge(false)}><img src={src} alt={alt} /></div>}
    </>
  )
}
