// Canonical input contract for pokemon-cards-css acb1197633e749a1fba4412231db2f6581586d00.
// Generated website copies must match this file. Do not modify the upstream shaders.
// base.css consumes --mask, except trainer-gallery-secret-rare.css explicitly disables it.
// Regular Holo, Cosmos, regular V and Trainer Gallery Holo use built-in patterns, not --foil.
export const HOLO_PROFILE_INPUTS = Object.freeze(Object.fromEntries([
  'swholo', 'cosmos', 'reverse', 'amazing', 'radiant', 'sunpillar', 'vfullart', 'vmax', 'vstar',
  'trainerfullart', 'rainbow', 'rainbowalt', 'swsecret', 'trainer-gallery', 'trainer-gallery-v',
  'trainer-gallery-vmax', 'trainer-gallery-secret', 'shinyrare', 'shinyv', 'shinyvmax',
].map(profile => [profile, Object.freeze({
  mask: profile !== 'trainer-gallery-secret',
  foilMap: !['swholo', 'cosmos', 'sunpillar', 'trainer-gallery'].includes(profile),
})])))

export function profileAssetRoles(profile) {
  if (!Object.hasOwn(HOLO_PROFILE_INPUTS, profile)) throw new Error('Unsupported Poke-Holo profile.')
  return Object.keys(HOLO_PROFILE_INPUTS[profile]).filter(role => HOLO_PROFILE_INPUTS[profile][role])
}

export function hasProfileAssets(effect) {
  if (!effect || !Object.hasOwn(HOLO_PROFILE_INPUTS, effect.foilProfile)) return false
  return profileAssetRoles(effect.foilProfile).every(role => Boolean(effect[role === 'mask' ? 'maskUrl' : 'foilMapUrl']))
}
