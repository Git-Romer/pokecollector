import { describe, expect, it } from 'vitest'

import { productImageUrl, resolveCardImageUrl } from './imageUrl'

describe('productImageUrl', () => {
  it('uses the opaque product image proxy for configured images', () => {
    expect(productImageUrl({
      image_url: 'https://images.example.test/box.webp',
      image_proxy_url: '/api/images/product/42?token=signed',
    })).toBe('/api/images/product/42?token=signed')
  })

  it('uses the existing card back without a configured image', () => {
    expect(productImageUrl({ id: 42, image_url: null, image_proxy_url: null })).toBe('/cardback.jpg')
    expect(productImageUrl(null)).toBe('/cardback.jpg')
  })
})

describe('resolveCardImageUrl', () => {
  const overrideUrl = '/api/images/card-override/0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0'

  it('loads the viewer override only while no catalogue artwork exists', () => {
    expect(resolveCardImageUrl({
      id: 'sv1-1_en',
      images_small: null,
      images_large: null,
      custom_image_url_override: 'https://images.example.test/my-card.webp',
      custom_image_proxy_url: overrideUrl,
    }, 'large')).toBe(overrideUrl)
  })

  it('keeps official artwork ahead of a manual override', () => {
    expect(resolveCardImageUrl({
      id: 'sv1-1_en',
      images_small: 'https://assets.example.test/small.webp',
      images_large: 'https://assets.example.test/large.webp',
      custom_image_proxy_url: overrideUrl,
    }, 'large')).toBe('/api/images/card/sv1-1_en/large')
  })

  it('falls back to the card-id proxy for other trainers', () => {
    expect(resolveCardImageUrl({ id: 'sv1-1_en', custom_image_url_override: null }))
      .toBe('/api/images/card/sv1-1_en/small')
  })
})
