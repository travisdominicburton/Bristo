import { useState } from 'react'
import { ImageOff } from 'lucide-react'

export default function Thumbnail({ src, className = '', children }) {
  const [failed, setFailed] = useState(null)
  const showImage = src && failed !== src
  return (
    <div className={`relative aspect-video shrink-0 overflow-hidden bg-raised ${className}`}>
      {showImage ? (
        <img
          src={src}
          alt=""
          referrerPolicy="no-referrer"
          onError={() => setFailed(src)}
          className="size-full object-cover"
        />
      ) : (
        <div className="grid size-full place-items-center text-muted">
          <ImageOff size={20} aria-hidden="true" />
        </div>
      )}
      {children}
    </div>
  )
}
