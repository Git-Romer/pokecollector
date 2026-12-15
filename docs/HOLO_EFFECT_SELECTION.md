# Published effects and Printing details

This is the normative application contract. It replaces the former per-card
compatibility registry and bundled source-binding catalogue. Historical research
files are evidence, not runtime permissions or instructions to add card IDs.

## One source of truth

The contribution website's public API owns which effects are **published** for an
exact `(cardId, language, canonical finish)`. The application asks that API. It
must not maintain another list of permitted cards, languages, candidate keys,
masks, or public asset fingerprints.

The application owns supported renderer capabilities and global tag meanings.
For every card, these values mean the same thing:

- `@holo/cosmos`, displayed as **Holo · Cosmos**, requests profile `cosmos`.
- `@holo/striped`, displayed as **Holo · Striped**, requests profile `swholo`.
- `@holo/reverse-standard`, displayed as **Reverse Holo · Standard**, requests
  profile `reverse`.
- Other supported profiles have global keys and labels in
  `backend/services/printing_treatments.py`. Renderer inputs remain defined in
  `frontend/src/utils/holoProfileInputs.js`.

An ordinary custom tag, even one named `Holo · Cosmos`, is not a mapped value.
Never infer a mapping from display text, rarity, a card ID or a similar image.
Mapped labels have the existing small, filled yellow four-point sparkle. The
sparkle is presentation, not stored text.

## The selection rule

For the exact card, language and canonical finish:

- **No published effect:** animation off; no mapped choices offered.
- **Exactly one published effect:** apply it automatically when Advanced Holo is
  enabled. No mapped tag is required and none is written automatically.
- **More than one published effect:** animation off until the entry has exactly
  one mapped tag requesting one of those published profiles.
- **An explicitly selected mapped tag:** request exactly its global profile. If
  that profile is unavailable, unsupported or invalid, stay off. Never substitute
  the only remaining effect or a matching-looking source.

Count published effects before testing the displayed base-image fingerprint.
A second effect bound to a different base image must not disappear from the
count and accidentally make the first effect automatic. Unsupported published
profiles also must not silently turn a multi-effect card into a singleton.

Advanced Holo controls animation only. Saving, displaying, filtering and exporting
Printing details do not depend on that setting. `Normal`, `Holo` and
`Reverse Holo` remain the canonical ownership/pricing variants. There is no new
finish selector or effect-specific price category.

## Discovery and writes

`GET /api/collection/printing-detail-options?card_id=...&lang=...&variant=...`
returns only supported profiles currently published for that exact identity,
translated into their global `key`, `value`, `name` and `foil_profile`.
Card IDs are exact API identities, with only the app's `_en`/`_de` suffix removed.
No fuzzy matching or German-specific exception is allowed.

The backend reads `GET /api/holo/list` from `HOLO_EFFECTS_API_BASE_URL`, defaulting
to the public contribution website. It uses a bounded, unauthenticated, read-only
client with redirects disabled. The frontend uses the same catalogue contract
through `VITE_HOLO_EFFECTS_API_BASE_URL`; deployments must point both at the same
publisher. Neither client contacts Malie at runtime.

- A metadata snapshot is cached for five minutes. Its identity index is built
  once per refresh, not by scanning the catalogue for every collection row.
- The editor's options query has a one-minute freshness window. Discovery is
  cached, not an instantaneous push subscription.
- An unavailable publisher is **unknown availability**, not proof of zero effects.
  Options and mapped-tag assignment return HTTP 503 rather than using expired
  availability. A failed refresh is briefly cached to avoid repeated requests.
- The editor explains a failed availability check and retains saved tags. Stale
  query data must not be offered as new choices after an error.
- A valid, freshly fetched empty catalogue really means no published options.

Collection add, update, snapshot and import paths share the same validation.
At most one mapped tag is allowed per entry; unrelated custom tags may coexist.
An incompatible edit is rejected, never silently changed or stripped. Different
physical treatments can be represented by separate collection entries.

Collection responses retain stable values and `effect_key`. The compatibility
field `printing_effect`, when present, is only a global selection hint. It is not
authoritative availability or an asset binding and contains no bundled candidate
key or asset hashes. The frontend does not depend on it. Best-effort
`mapped_treatment_available` and its list filter describe the backend's current
catalogue snapshot; a publisher outage must not rewrite stored metadata.

## Integrity stays mandatory

Removing bundled fingerprints does **not** remove verification. The renderer:

1. Selects the exact published profile from the public list.
2. Verifies the currently displayed card image's fingerprint against the API's
   `baseImageSha256` for that design.
3. Checks the public current-version response and immutable version manifest for
   matching card, language, finish, profile, revision, version and base identity.
4. Requires the exact supported renderer input roles and version-owned asset
   paths, with bounded bytes, correct PNG metadata and matching SHA-256 hashes.

Any failure leaves the effect off. No other card, language, revision, mask or foil
map is a fallback. Source masks can legitimately differ between cards; those
bindings belong in the publisher's manifests, not application code.

Poké Ball and Master Ball are distinct treatments, not synonyms for standard
reverse. Their labels and historical evidence remain separate. Until a distinct
published identity and supported renderer exist, do not offer either as a mapped
choice or reinterpret it as `reverse`. Custom descriptive tags remain possible.

## Cache and offline behavior

Collection grid/list/detail rendering, full-screen views and collection downloads
use the same selection function. Download deduplication includes the selected
mapped value, not the obsolete backend binding hint, so two copies of one card
with different mapped tags can retain both effects.

Offline rendering can use a previously validated catalogue, manifest, card
fingerprint and assets. It cannot discover a publication or withdrawal that
happened while offline. After a successful online refresh, an empty or changed
catalogue takes precedence over old cached assets. A missing selected profile
never falls back to another one. Explicit downloads report catalogue/storage
failure instead of falsely claiming successful durable completion.

## Adding an effect

For a new card or another effect using an already-supported renderer:

1. Prepare and qualify the exact source, preserving original hashes, decisions
   and source-to-public normalization evidence.
2. Obtain the required import/publication approval and publish through the
   contribution workflow.
3. Verify its public catalogue entry, current version, manifest and assets.
4. After normal metadata refresh, the app discovers it automatically. Check
   zero/one/multiple selection and exact base-image compatibility.

**Do not add an app card allowlist, per-language binding, bundled asset hash or
per-card selector rule. No application release is needed for this case.**
A genuinely new renderer capability or a new treatment identity not represented
by the publisher schema may require coordinated API/renderer work. That is not
permission to introduce a per-card registry.

Import preparation is not publication. Representative rendering is not individual
owner approval or physical fidelity proof. API availability is not a claim that
all Malie sources have been investigated or approved.

## Regression checkpoints

Keep focused coverage for:

- An arbitrary previously unknown card becoming available through API data alone.
- Zero, one and several published effects, with and without a mapped selection.
- Global Cosmos/Striped/Reverse meanings, language and finish isolation, and custom
  tags with the same display text.
- A selected profile being withdrawn, API failure versus an empty list, refresh
  expiry, and saved metadata remaining untouched.
- Multiple effects with different base images; exact identity, manifest and asset
  verification; no replacement from historical bundled hints.
- Editor options and error states, mapped-tag writes and serialization,
  collection views, and separate offline downloads for distinct mapped tags.

Focused tests live in `backend/tests/test_holo_catalogue.py`,
`test_dynamic_printing_treatments.py`, `test_mapped_printing_details.py`, the global
printing-treatment tests, `frontend/src/utils/holoEffects.test.js`, and Printing
details component/browser tests. Run them with synthetic data and isolated
storage. Do not start production entrypoints or use production databases.

Historical evidence is retained under `docs/`, including
`historical/printing_treatment_bindings.json`. The old generator is retired as a
runtime workflow; its importable reconstruction function only explains the old
evidence. Do not regenerate or ship that file as an application permission list.
