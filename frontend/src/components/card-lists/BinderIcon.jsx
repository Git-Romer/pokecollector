import { useState } from 'react'
import { BookOpen } from 'lucide-react'

const SPRITE_BASE_URL = 'https://raw.githubusercontent.com/PokeAPI/sprites/master/sprites/pokemon/versions/generation-v/black-white/animated'

export default function BinderIcon({ binder, size = 22, className = '' }) {
  const [failedSource, setFailedSource] = useState(null)
  const source = binder?.icon_pokemon_id ? `${SPRITE_BASE_URL}/${binder.icon_pokemon_id}.gif` : null
  return source && failedSource !== source
    ? <img src={source} alt="" width={size} height={size} className={`object-contain pixelated shrink-0 ${className}`} onError={() => setFailedSource(source)} />
    : <BookOpen size={size} aria-hidden="true" className={`shrink-0 ${className}`} style={{ color: binder?.color || '#EE1515' }} />
}
