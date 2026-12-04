const VERSION = /^\d+\.\d+\.\d+$/
export const validReleaseVersion = value => typeof value === 'string' && VERSION.test(value)
export function compareReleaseVersions(left, right) {
  const a = left.split('.').map(Number)
  const b = right.split('.').map(Number)
  for (let i = 0; i < 3; i++) {
    if (a[i] !== b[i]) return a[i] > b[i] ? 1 : -1
  }
  return 0
}
export function newerSeenVersion(...versions) {
  return versions.filter(validReleaseVersion).sort(compareReleaseVersions).at(-1) || null
}
export function selectReleaseNotes(payload, loadedVersion, seenVersion, manual = false) {
  if (payload?.current_version !== loadedVersion || !Array.isArray(payload?.releases)) return []
  const entries = payload.releases
    .filter(entry => validReleaseVersion(entry?.version) && compareReleaseVersions(entry.version, loadedVersion) <= 0)
    .sort((a, b) => compareReleaseVersions(b.version, a.version))
  if (manual) return entries
  if (!validReleaseVersion(seenVersion)) return entries.slice(0, 1)
  return entries.filter(entry => compareReleaseVersions(entry.version, seenVersion) > 0)
}

export function advanceReleaseBaseline(record, loadedVersion) {
  if (record?.version === loadedVersion) return record
  const previous = validReleaseVersion(record?.version) ? record.version : null
  if (previous && compareReleaseVersions(previous, loadedVersion) > 0) {
    return { version: previous, from: previous }
  }
  return { version: loadedVersion, from: previous }
}


export function releaseNoteSections(markdown) {
  const body = markdown.replace(/\r\n/g, '\n').trim()
  const sections = body.split(/(?=^## )/m)
  if (!sections[0]?.startsWith('## Release notes\n')) return { notes: body, technical: '' }
  const notes = sections[0].replace(/^## Release notes[ \t]*\n/, '').trim()
  const technical = sections.slice(1).join('').replace(/^## Technical changelog[ \t]*\n/, '').trim()
  return { notes, technical }
}
