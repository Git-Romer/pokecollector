# In-app updates and release notes

The update banner describes a browser service-worker update, not a Docker upgrade. Server upgrades are still performed by the installation owner.

## Release-note source

Published GitHub Releases in `Git-Romer/pokecollector` are the source of truth. No manually maintained release-note JSON library is shipped. `GET /api/releases/` keeps the existing current-user authentication dependency and returns `current_version`, `current_release_available` and newest-first `releases`. `?since=1.63.2` selects only later entries up to the installed backend version; invalid versions return HTTP 422. Drafts, prereleases and non-version tags are excluded.

The backend uses public HTTPS requests without a token. It refreshes at most hourly when the installed release exists, or every five minutes while publication is pending. Conditional requests revalidate every page, including historical notes. A bounded, atomic last-good cache at `/app/data/cache/github-releases.json` survives restarts; `POKECOLLECTOR_RELEASE_CACHE` overrides its path. This file is disposable downloaded data, not an authoring source. Outages, rate limits and incomplete pagination retain the previous complete snapshot with retry backoff. An installation with no cache returns an empty list rather than fabricated notes. Notes already downloaded by the frontend remain in its query cache for that session; a cold browser still needs the backend endpoint.

The app renders Markdown headings, lists, emphasis and links without executing raw HTML or loading embedded images. Release notes are English-only regardless of the app language. Structured history entries show the English highlights, with the original technical changelog and contributor credits available in a collapsed disclosure. Unknown formats and upgrade warnings before the structured section remain visible in full instead of being silently discarded. Older releases without the new format retain their complete original published notes; their existing bullets provide an English summary until the release description is edited.

## Required PR section

Every PR needs this section, including translations, dependency updates, documentation and internal maintenance. Describe an internal-only change honestly instead of claiming a visible improvement. Keep it current throughout the PR. The checker requires one section, 1–12 non-placeholder English bullet points, with at most 500 characters per bullet:

```markdown
## Release notes

- See what changed after updating, and browse earlier releases from the version in Settings.
- Apply browser updates from older tabs without discarding staged scanner photos.
- Enable Advanced Holo when no preference has been saved, while preserving explicit off choices.

```

Do not include deployment details, test-system details, credentials or private-repository links. Preserve accurate contributor credit in the PR and generated technical changelog.

## Final pre-merge review

A maintainer must compare the notes with the final complete diff, not just the original contributor description. Correct claims that later commits changed, removed or added. Check the English notes, user-facing wording, credit and the scope of any breaking changes.

Only after that review, generate a stamp for the current PR head and exact note content:

```sh
gh pr view 123 --json body,headRefOid | node scripts/release-notes.mjs review-key /dev/stdin
```

Paste the resulting `<!-- release-notes-reviewed: ... -->` comment into the PR description, replacing any previous stamp. The stamp is a mechanical freshness receipt, not proof of reviewer identity or semantic correctness. It must not be generated automatically by contributor or release workflows. A maintainer is responsible for adding it only after the actual review.

Draft PRs may defer the stamp but still need notes. Ready PRs fail the `release-notes` check if the stamp is absent or stale. Any new commit or note edit invalidates it and requires another review. Editing unrelated PR context does not invalidate it. PR open, edit, synchronize and ready/draft events rerun validation. After the workflow has run on GitHub, configure `release-notes` as a required check in the repository ruleset; adding a workflow file alone does not prevent a maintainer from merging around it. This change does not modify repository settings or merge PRs.

## Coordinating PR updates

The PR check waits a fixed 15 seconds for closely spaced head/body updates, then
reads the current PR description through GitHub's read-only API. It validates
only the exact head that triggered the check, not a newer commit with an older
checkout. It reads back the PR after validation too: changed notes or draft
status are checked again once, including changes made during a passing check.
Continued edits and API errors fail closed. A replaced head retires only that
obsolete run; its replacement must pass independently. No stamp is generated.

This reduces outdated-event failures; it does not make unfinished PRs valid.
Provide meaningful notes even on bot PRs, finish code and automated version
updates, then review and stamp the final diff. A current missing version bump,
missing notes or stale final review still fails and can still send a failure
email. Notifications and the strict release-time validator are unchanged.

## Automatic release workflow

The main-branch VERSION push still triggers the existing release pipeline. Before creating a new draft, it finds the single merged PR associated with that exact release commit, validates its final-review stamp, and copies its Release notes section into the release description. GitHub's generated PR links, contributor mentions and version comparison remain under `## Technical changelog`. The release is published only after the existing image and asset checks. No shell evaluates PR prose. Draft recovery revalidates the PR and refreshes its notes before publication. Recovery of an already published release preserves its body rather than rewriting public history.

A direct VERSION push without an associated reviewed PR intentionally cannot create a new release. For a merged PR whose notes need correction before a failed release is retried, review and update that PR's section and stamp first. Do not silently fall back to technical PR titles or fabricate highlights.

Editing historical GitHub release descriptions is a separate public change. Add evidence-based highlights while retaining original details, credits and comparison links. Do not move tags, replace assets or change release ordering. The backend cache picks up approved note edits without an app rebuild.

## Popup and acknowledgements

The frontend announces notes only when backend and loaded frontend versions match and the installed release has been published. A waiting worker alone does not open the popup. While publication is pending, the frontend retries and still permits browsing published history, without acknowledging the unavailable release.

First use without a recorded previous version shows only the current release. Later updates show documented releases newer than the previously loaded frontend version. The per-user loaded-version marker and the acknowledgement are separate; reloads preserve the original baseline. Downgrades do not repeat already acknowledged notes.

Closing the automatic popup acknowledges the loaded version through the existing `PUT /api/settings/` endpoint:

```json
{"release_notes_seen_version": "1.64.0"}
```

A per-user local-storage marker suppresses duplicates when that settings write fails offline. Clicking the version under Settings → About the app opens all available history. Closing manual history does not acknowledge an unpublished release.

## Browser update lifecycle

Clicking Update checks unsaved-work guards before activating a waiting worker. If another tab already activated it, the old document reloads once instead of waiting for an event that already happened. Blocked or not-applied results do not open the updating screen. The banner's transparent outer area does not intercept unrelated controls. The manual reload fallback remains available if automatic activation stalls.

Real-worker tests serve synthetic APIs over ordinary HTTP, wait for the document's deferred registration and completed worker installation, and simulate new build IDs as well as new worker bytes. Cover consecutive updates, exactly one reload, stale multi-tab prompts, staged-photo protection, offline startup and worker reset. Match Chromium to Playwright's browser manifest. Plain-HTTP LAN previews cannot exercise service workers outside a secure context; Chromium coverage does not establish physical Safari support.

## Advanced Holo defaults

Backend and first-paint frontend defaults enable `holo_effects_enabled` when no saved preference exists. A saved `"false"` remains off. No database migration or bulk rewrite changes existing choices. The existing settings API remains available for explicitly enabling or disabling Holo. Card, finish and language eligibility, reduced-motion handling and gesture-required motion permissions are unchanged.
