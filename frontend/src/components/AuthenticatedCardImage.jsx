import { useCardImageSource } from './useCardImageSource'

// Small preview surfaces that do not use CardImage's framed loading/error UI.
export default function AuthenticatedCardImage({ src, alt = '', ...props }) {
  const artwork = useCardImageSource(src)
  return <img {...props} src={artwork.src || '/cardback.jpg'} alt={alt} />
}
