import { describe, expect, it, vi } from 'vitest'
import { loadCardImage } from './authenticatedCardImage'

const image = () => ({ ok: true, blob: async () => new Blob(['image'], { type: 'image/png' }) })
const urls = () => ({ createObjectURL: vi.fn(() => 'blob:private-image'), revokeObjectURL: vi.fn() })

describe('authenticated card artwork', () => {
  it('authenticates personal fallback images through the same Blob lifecycle', async () => {
    const src = '/api/images/card-override/00000000-0000-4000-8000-000000000001?v=1111111111111111'
    const fetchImpl = vi.fn(async () => image())
    const objectUrls = urls()
    const result = await loadCardImage(src, { token: 'synthetic-token', fetchImpl, objectUrls })
    expect(fetchImpl).toHaveBeenCalledWith(src, expect.objectContaining({ headers: { Authorization: 'Bearer synthetic-token' } }))
    expect(result.src).toBe('blob:private-image')
    result.release()
    expect(objectUrls.revokeObjectURL).toHaveBeenCalledOnce()
  })

  it('sends the bearer token in a header, never in the image URL', async () => {
    const fetchImpl = vi.fn(async () => image())
    const objectUrls = urls()
    const result = await loadCardImage('/api/images/card/custom-example/large', {
      token: 'synthetic-token', fetchImpl, objectUrls,
    })
    expect(fetchImpl).toHaveBeenCalledWith('/api/images/card/custom-example/large', expect.objectContaining({
      headers: { Authorization: 'Bearer synthetic-token' },
    }))
    expect(result.src).toBe('blob:private-image')
    expect(result.active).toBe(true)
    result.release()
    expect(result.active).toBe(false)
    expect(objectUrls.revokeObjectURL).toHaveBeenCalledWith('blob:private-image')
  })

  it('never sends a token to external, scheme-relative or unrelated URLs', async () => {
    const fetchImpl = vi.fn()
    for (const src of ['https://outside.example/image', '//outside.example/image', '/api/collection/photo', 'blob:existing', '/cardback.jpg']) {
      const result = await loadCardImage(src, { token: 'synthetic-token', fetchImpl })
      expect(result.src).toBe(src)
      result.release()
    }
    expect(fetchImpl).not.toHaveBeenCalled()
  })

  it('uses the static card back for redirects without following or serving a cached private image', async () => {
    const fetchImpl = vi.fn(async () => ({ ok: false, status: 0, type: 'opaqueredirect' }))
    const result = await loadCardImage('/api/images/card/example_en/small', { token: 'synthetic-token', fetchImpl })
    expect(fetchImpl.mock.calls[0][1].redirect).toBe('manual')
    expect(result.src).toBe('/cardback.jpg')
  })

  it('rejects unauthorized responses instead of retrying anonymously', async () => {
    const fetchImpl = vi.fn(async () => ({ ok: false, status: 401 }))
    await expect(loadCardImage('/api/images/card/custom-example/small', {
      token: 'expired', fetchImpl,
    })).rejects.toThrow('Artwork unavailable')
    expect(fetchImpl).toHaveBeenCalledTimes(1)
  })

  it('supports intentional anonymous public and single-user requests', async () => {
    const fetchImpl = vi.fn(async () => image())
    await loadCardImage('/api/images/card/example_en/small', { fetchImpl, objectUrls: urls() })
    expect(fetchImpl.mock.calls[0][1].headers).toEqual({})
  })

  it('passes cancellation to the fetch and does not create a blob after cancellation', async () => {
    const controller = new AbortController()
    const objectUrls = urls()
    const fetchImpl = vi.fn(async () => {
      controller.abort()
      return image()
    })
    await expect(loadCardImage('/api/images/card/custom-example/small', {
      signal: controller.signal, fetchImpl, objectUrls,
    })).rejects.toThrow()
    expect(fetchImpl.mock.calls[0][1].signal).toBe(controller.signal)
    expect(objectUrls.createObjectURL).not.toHaveBeenCalled()
  })
})
