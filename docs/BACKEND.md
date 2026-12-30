# Backend Reference

FastAPI app entry point: `backend/main.py`.

## API request limits

The default limit is 60 requests per minute for each client address and exact
URL path, including routes registered through `include_router()`. Requests over
that budget return HTTP `429` (Too Many Requests). Query parameters do not create
separate budgets. Different card-image paths have independent budgets, so a page
with more than 60 different thumbnails does not exhaust one shared image budget.

With the bundled Compose proxy configuration, the backend sees Nginx's address,
so browsers share each path's budget. For example, an active scan list polls every
three seconds: three devices can use the entire 60-request budget in a minute,
even before initial fetches or retries. If requests receive `429`, reduce repeated
requests and wait for the budget to renew. This fix restores enforcement; it does
not change polling intervals, authentication or proxy trust. Do not broadly trust
forwarded client-address headers while the backend is directly reachable.

## API Routes

### Auth

| Method | Path | Notes |
|--------|------|-------|
| POST | `/api/auth/login` | Username/password login |
| GET | `/api/auth/me` | Current authenticated user |
| GET | `/api/auth/mode` | Public authentication capabilities, including local/mixed/OIDC-only mode, password-login support, OIDC availability and configured provider label |
| PUT | `/api/auth/mode` | Admin-only toggle for legacy local single-user vs multi-user mode; environment-pinned `AUTH_MODE` cannot be changed here |
| GET | `/api/auth/oidc/start` | Start browser-bound OIDC authorization-code + PKCE flow; fixed provider redirect |
| GET | `/api/auth/oidc/callback` | Validate and consume provider callback; redirects to the fixed frontend completion path |
| POST | `/api/auth/oidc/complete` | Redeem the one-use browser handoff; returns an app token for login or `{ linked: true }` for account linking |
| GET | `/api/auth/oidc/identity` | Current user's safe identity status: `{ linked, display_name, unlink_permitted }`; no subject or provider tokens |
| POST | `/api/auth/oidc/link` | Mixed mode only; requires bearer session, current local password, exact Origin/JSON request and fresh provider authentication |
| POST | `/api/auth/oidc/unlink` | Mixed mode only; requires current password and explicit confirmation; removes only the current user's configured-issuer identity |
| GET | `/api/auth/users` | Admin-only user list |
| POST | `/api/auth/users` | Admin-only user creation |
| PUT | `/api/auth/users/{user_id}` | Admin-only user update |
| DELETE | `/api/auth/users/{user_id}` | Admin-only user delete; cascades owned data cleanup |
| PUT | `/api/auth/me/password` | Change password with current password |
| PUT | `/api/auth/me/force-password` | Complete required first-login password change |
| PUT | `/api/auth/me/avatar` | Update current user's avatar |
| PUT | `/api/auth/me/username` | Update current user's profile name |

Password-login request bodies are limited to 8 KiB before form parsing. The
limit applies to both URL-encoded and multipart forms, including streamed
requests. Oversized requests return HTTP `413` with a JSON `detail` and
`Cache-Control: no-store`; ordinary login forms and other upload endpoints are
unchanged.

Password-login attempts are throttled in a 60-second fixed window by the
resolved client address and by the normalised username: at most 5 attempts for
one client and username, and at most 20 attempts from one client across all
usernames. Throttled requests return HTTP `429` with `Retry-After` and
`Cache-Control: no-store`. The client address is the address the server
attributed to the connection; a forwarded address is used only when the
immediate peer is a trusted proxy. The limiter is per process and complements
the global default limit.

OIDC behavior, configuration, rollout and host-only identity recovery are
documented in [OpenID Connect Authentication](OIDC_AUTHENTICATION.md). OIDC
identity resolution uses exact `(issuer, subject)` pairs; email is not an
identity key. OIDC-only startup requires an active linked administrator and
never performs implicit admin bootstrap.

### Cards

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/cards/search` | Local card search |
| POST | `/api/cards/pricing-warnings` | Read-only batch check for possible Cardmarket product collisions |
| GET | `/api/cards/artist-checklist` | Every catalogue card by an artist with per-printing ownership and progress |
| GET | `/api/cards/artists` | Artist directory with per-artist owned counts and missing value |
| GET | `/api/cards/custom` | List the current user's custom cards and shared templates |
| POST | `/api/cards/custom` | Create an owner-scoped custom card |
| POST | `/api/cards/custom/{card_id}/clone` | Copy a shared template into an independent private card |
| PUT | `/api/cards/custom/{card_id}` | Owner-only custom-card update |
| DELETE | `/api/cards/custom/{card_id}` | Owner-only custom-card delete |
| GET | `/api/cards/custom/matches` | Pending custom-card migration matches |
| POST | `/api/cards/custom/migrate/{match_id}` | Migrate custom card to API card |
| POST | `/api/cards/custom/dismiss/{match_id}` | Dismiss match |
| GET | `/api/cards/{card_id}/lang/{lang}` | Resolve equivalent card in another language |
| GET | `/api/cards/{card_id}/price-history` | Price history |
| GET | `/api/cards/{card_id}/valuation` | Matching-variant value with source and selected-currency conversion |
| GET | `/api/cards/{card_id}/uk-prices` | Optional UK prices from WhatTrack, asked with the current user's own key |
| PUT | `/api/cards/{card_id}/custom-image` | Set/clear the signed-in trainer's HTTPS fallback image for an API card with no TCGdex artwork; `scope="shared"` edits the installation-wide fallback and requires an administrator |
| GET | `/api/cards/{card_id}` | Card detail |
| POST | `/api/cards/recognize` | Card recognition through the user's configured vision provider |
| POST | `/api/cards/recognize/jobs` | Sanitize and enqueue up to 50 persistent scan photos |
| GET | `/api/cards/recognize/jobs` | Current user's active/actionable scan jobs |
| GET | `/api/cards/recognize/jobs/{job_id}` | User-scoped scan job and review items, resolved items included (collapsed row) |
| GET | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/image` | Private sanitized review photo |
| GET | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/candidates/{index}/image` | A candidate's full-resolution artwork, served from the shared image cache |
| POST | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/resolve` | Confirm/dismiss an item and delete its queued photo |
| POST | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/resolve-and-add` | Atomically add the selected card and resolve the queued item |
| POST | `/api/cards/recognize/jobs/{job_id}/items/{item_id}/retry` | Retry one reviewable item individually |
| DELETE | `/api/cards/recognize/jobs/{job_id}` | Delete a job and its queued photos |

`POST /api/cards/pricing-warnings` accepts a JSON body such as
`{"card_ids": ["me06-136_en", "me06-033_en"]}` with 1 to 500 local card IDs
(each 1 to 200 characters). It follows the normal card API authentication and
catalogue-visibility rules and returns `{"warnings": {"<card_id>": [...]}}`.
Each warning has `code: "shared_cardmarket_product"`,
`severity: "possible_mismatch"`, the numeric `product_id`, and `other_cards`
with `id`, `name`, `number`, `rarity`, `set_id` and `lang`.

The check compares different card numbers within the same set and language.
Repeated finishes and zero-padding differences in the same number do not count.
Every requested ID has a result; missing, invisible, custom, unnumbered and
unaffected cards have empty lists. Detection uses only the currently synced local
catalogue, so an empty list is not independent verification of a price, and an
unsynced other printing cannot be detected. Shared products can be legitimate.
The endpoint performs no provider calls and changes no prices, product links or
collection data. Its SQL reads are batched by localized set, not per requested
card. Clients can use it without the frontend; response models are also available
in the generated OpenAPI documentation.

`GET /api/cards/search` accepts `q` (with `name` as a compatibility alias),
`number`, `set_id`, `type`, `category`, `subtype`, `rarity`, `artist`,
`rule_text`, `hp_min`, `hp_max`, `dex_id`, `lang`, `ownership`, `sort_by`,
`sort_order`, `page`, and `page_size`. `ownership=owned|missing` keeps cards
whose collection quantity is positive or zero respectively, and the response
carries an `owned_count` alongside `total_count`. Text filters are
accent-insensitive. `rule_text`
searches card effects plus attack/ability names and effects. Card numbers use
the same leading-zero and alphanumeric matching as exact lookup, and `q` also
recognizes code-number pairs such as `PFL 001` or `30C 001`. Set codes may start
with a digit. A code that matches no set falls back to the name search, so card
names that look like a code-number pair (`151 025`) stay reachable.

`GET /api/cards/artist-checklist` takes `artist`, `artist_match`, `lang`,
`ownership`, `sort_by` (`number`, `name`, `price`), `sort_order`, `price_field`,
`page` and `page_size`. The artist page sends `artist_match=exact`, matching the
trimmed catalogue name exactly so similarly named artists stay separate. API
clients can use `artist_match=contains` (the compatibility default) for an
accent-insensitive substring search; unknown matching modes return HTTP 400. Rows are grouped by card identity (`tcg_card_id`), so one card
with several language printings appears once; with `lang=all` a card counts as
owned when any printing is owned, while a specific `lang` judges only that
printing. Ownership filters the returned page only: the response reports
`owned_count`, `total_count`, `progress` and `missing_value` over the whole
artist scope plus `list_count` for the filtered list being paged, and the
matched `artists`, and each row carries its `printings` with per-language
ownership.

`GET /api/cards/artists` is the directory behind that page: it takes `q`
(accent-insensitive substring on the artist name), `lang`, `sort_by` (`name`,
`cards`, `progress`, `missing`), `sort_order`, `page` and `page_size`, and
returns one row per artist with `total_count`, `owned_count`, `missing_count`,
`progress`, `missing_value` and the artist's `languages`. Card identities are
grouped exactly as in the checklist, so a single matching artist reports the
same totals on both pages. Only an explicit substring checklist scope can merge
several artists; directory links always request the exact artist. The default sort
is completion descending (`sort_by=progress&sort_order=desc`), with artist names
ascending as the stable tie-breaker. Explicit sort parameters override it.

Each artist also includes `preview_cards`, the three highest-valued distinct
card identities in the visible catalogue, independent of ownership. `lang`
restricts both the counts and previews. For `lang=all`, the highest-valued visible
language printing represents each identity, so translated versions cannot take
multiple slots. Ties use the canonical identity and printing ID for stable order.
Artists with fewer than three identities return fewer cards; unpriced identities
fill any remaining slots after priced cards, with a null amount rather than zero.

On both endpoints, the optional `price_field` query parameter selects the shared valuation field
(default `price_trend`, with the same Cardmarket fallbacks and matching-variant
TCGplayer EUR conversion as other valuations). German TCGplayer fallback respects
`cross_language_price_fallback`; other non-English languages do not gain it.
Missing-value totals and checklist price sorting use those same resolved EUR
values, not raw provider amounts. For a grouped identity, the first priced visible
printing is selected in display-language, English, Japanese, then canonical
language order. Unknown prices contribute nothing to the missing-value estimate
and sort last, without changing the printing's stored prices. The frontend sends
the account's price preference to both endpoints.

The directory scans lightweight visible catalogue columns once per request,
with bounded ownership/settings queries, and values gallery artwork only for
the requested artist page. Rendering windowing does not eliminate that backend
scan; larger installations should measure API latency separately from rendering.

Preview entries include `id`, `tcg_card_id`, `name`, `lang`, `images_small`,
`images_large`, and a `valuation` object with its amount and price provenance.
Artwork can be requested through `/api/images/card/{id}/small`. Ranking uses
locally synchronized prices and does not trigger provider requests or updates.

Custom cards belong to exactly one user. Owners may publish a card as a shared template, but other users must clone it before using it in collections, wishlists, binders, products, or trades. Clones have independent IDs, metadata, images, and prices. Manual image URLs must use public HTTPS destinations and are fetched through the size-limited image proxy. During upgrade, existing custom cards become shared templates owned by the first-created admin account, while each other referencing user receives one private clone and keeps their existing references.

Catalogue card image fallbacks are per trainer. `PUT /api/cards/{card_id}/custom-image` stores the caller's own fallback in `card_image_overrides`; resolution is official TCGdex artwork, then the viewer's own fallback, then the installation-wide `cards.custom_image_url`, then the card back. The source URL (`custom_image_url_override`) and revisioned `/api/images/card-override/{uuid}?v=...` path (`custom_image_proxy_url`) are returned only in that owner's authenticated payloads; public profile and binder payloads never carry them. The proxy requires owner authentication before reading cached bytes or returning a conditional response, and returns private, no-store raster artwork. The frontend fetches it with the bearer header and displays a temporary Blob URL, never a token in the URL.

Personal fallbacks are included in opted-in offline collection downloads and stored only in the current account's device cache, not the service worker's public image cache. Changing the source changes the proxy revision. Logout, account switch and disabling offline storage invalidate the account cache; a live authorization denial never reuses saved bytes. A disconnected device learns server-side changes only after reconnecting. The installation-wide fallback is edited with `scope="shared"` on the same endpoint and requires an administrator; there is no separate administrator UI for it. Scanner candidate and recognition images keep using official or shared fallback artwork rather than personal fallbacks, so recogniser comparisons stay on catalogue artwork.

#### Card valuation

`GET /api/cards/{card_id}/valuation` is authenticated and uses the same EUR valuation as collection totals. Optional query parameters are `variant` (a supported collection variant), `price_field` (for example `price_trend` or `price_avg7`), and `currency` (an uppercase three-letter currency code, default `EUR`). Without a variant, a holo-only card uses Holo; otherwise Normal is selected.

The selected Cardmarket field and its existing market-price fallback take precedence. If neither is usable, the matching TCGplayer Normal, Holo, Reverse Holo, or First Edition market price supplied through TCGdex is converted from USD using the rate saved during price upserts. English cards are eligible directly. German cards are eligible only when the existing admin setting `cross_language_price_fallback` is enabled (default `true`); this is an English-market estimate, not a German-market quote. The existing `PUT /api/settings/` endpoint controls that preference, and `GET /api/settings/` reads it back. Card payloads expose the derived `tcgplayer_fallback_allowed` flag so frontend valuation agrees with APIs and portfolio totals. Other and unknown card languages are not newly opted into this marketplace fallback. Existing cross-language Cardmarket references remain unchanged. Eligibility follows the physical card's language, not the interface language. Other variants never borrow a different edition or finish. Raw TCGplayer fields stay in USD and stored Cardmarket fields stay in EUR. The existing amber price-fallback indicator is reused, with `TCGplayer (EN)` identifying the marketplace source. A later sync that restores a usable Cardmarket price takes priority automatically.

The response includes `amount`, `currency`, `amount_eur`, `source` (`cardmarket`, `tcgplayer`, or `null`), `source_amount`, and `source_currency`. A TCGplayer quote also includes `usd_to_eur`. For example, a USD 8 first-edition price with a saved USD/EUR rate of 0.9 has `amount_eur: 7.2`, independently of the requested display currency. Missing prices or a missing saved USD/EUR rate return zero with a null source, not dollars labelled as euros. A failed display-currency conversion returns HTTP 503 rather than an invented amount. Nonexistent or inaccessible private custom cards return HTTP 404.

Valuation does not trigger a sync. Existing sync APIs refresh the raw provider prices and saved conversion; a provider outage can reuse the last saved exchange rate. Price-history records retain their existing Cardmarket meaning. Manual price overrides are separate from this fallback.

#### Optional UK prices (WhatTrack)

`GET /api/cards/{card_id}/uk-prices` returns ungraded prices in pounds from [WhatTrack](https://whattrack.io), looked up with the key the current user saved through `PUT /api/settings/whattrack`. Without a key it answers `not_configured` and nothing leaves the server. The response has `status` (`ok`, `not_configured`, `invalid_key`, `limit_reached`, or `unavailable`), `currency` (`GBP`), `as_of`, and `prices` with one entry per variant: `variant`, `amount`, and `basis` (`uk_sales` or `estimate`).

These prices are for display only. They are not written to `cards` or the price history and do not affect valuations, totals, or alerts. `services/whattrack.py` keeps answers in memory for 12 hours per user and card, and stops asking after a 429 until the time WhatTrack names. A backend restart empties that cache.

A card is matched by set, number, and name, and only when exactly one card fits; otherwise `prices` is empty. English, Japanese, Korean, and Chinese cards are supported. Custom cards and other languages return no prices.

### Set display metadata

`GET /api/sets/?lang=de&name_lang=en` keeps each set's original `name`, `lang`,
`release_date`, identity and collection counts. It adds nullable `translated_name`
and `translated_name_lang` fields. Without `name_lang`, the user's own app-language
setting is used; it is independent of the card-language filter.

Translations come from the locally synchronized catalogue and require exactly one
set in the requested name language with the same canonical `tcg_set_id`. Missing,
blank or ambiguous names return null for both fields. No upstream requests or
catalogue writes are triggered to obtain a translation. Unsynchronized names and
UI-only languages without TCGdex catalogue support (such as Swedish and Danish)
therefore have no translated label. Regional sets with different identifiers are
not matched by similar names, abbreviations or dates. This is not machine
translation or an inferred equivalence between Japanese and international sets.

Clients can format the unchanged ISO release date in their display locale. The
Sets page uses month/year in the selected app language with UTC calendar handling,
so time-zone conversion cannot move a release into the preceding month.

### Collection, Sets, Wishlist, Binders

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/collection/` | User-scoped collection |
| GET | `/api/collection/unfiled-summary` | Current user's visible collection rows with no physical-list allocation, returned as integer `{items, copies}`. Any allocation to a collection Binder (including legacy null types) or Real Deck excludes that entire row; planned lists do not reserve copies. Read-only and protected by the ordinary collection authentication policy, including supported single-user mode. |
| GET | `/api/collection/by-species` | Owner-scoped groups with collection rows, copies and canonical value; accepts `price_field`, `rule_text`, and species-name `language` (`en` or `de`). Every visible row occurs once, under its first valid species, or in `other` for Trainer, Energy, custom and unclassified cards. `groups` use National Dex order; each group includes `dex_id`, `name`, `printing_count`, `copies`, `total_value`, `items`. `other` contains `copies`, `total_value`, `items`; `summary` covers `entries`, `copies`, `total_value`. The existing collection endpoint remains unchanged. |
| GET | `/api/collection/user/{user_id}` | View another user's collection (read-only, auth required). Purchase prices and product sources are omitted unless the caller is the owner. |
| POST | `/api/collection/` | Add to collection |
| POST | `/api/collection/bulk-add` | Bulk-add selected cards; commits each item independently and reports added/updated/failed counts |
| POST | `/api/collection/import-csv` | Strict CSV collection import with all-or-nothing validation |
| GET | `/api/collection/printing-detail-options` | Compatible effect-mapped tags for the exact `card_id`, `lang`, and canonical `variant` |
| GET | `/api/collection/printing-detail-tags` | List reusable printing-detail tags for the current user |
| POST | `/api/collection/printing-detail-tags` | Create or reuse a normalized tag |
| PUT | `/api/collection/printing-detail-tags/{tag_id}` | Rename an owned reusable tag |
| DELETE | `/api/collection/printing-detail-tags/{tag_id}` | Delete an owned reusable tag and its associations |
| PUT | `/api/collection/{item_id}` | Update collection item |
| DELETE | `/api/collection/{item_id}` | Delete collection item |
| GET | `/api/collection/{item_id}/photo` | Read the owner's private photo for that card identity |
| POST | `/api/collection/{item_id}/photo` | Store/replace one sanitized owner photo for that card identity |
| DELETE | `/api/collection/{item_id}/photo` | Delete the owner's photo for that card identity |
| GET | `/api/collection/stats/summary` | Collection summary |
| GET | `/api/sets/` | List sets; optional `lang` filters catalogue language, optional `name_lang` selects translated-name metadata (defaults to the authenticated user's app language) |
| GET | `/api/sets/new` | Newly detected sets |
| POST | `/api/sets/mark-seen` | Mark new-set badges seen |
| GET | `/api/sets/{set_id}` | Set detail |
| GET | `/api/sets/{set_id}/checklist` | Set checklist |
| GET | `/api/wishlist/` | Wishlist |
| POST | `/api/wishlist/` | Add wishlist item |
| PUT | `/api/wishlist/{item_id}` | Update wishlist quantity and price alerts |
| DELETE | `/api/wishlist/{item_id}` | Remove wishlist item |
| GET | `/api/binders/` | Binders |
| POST | `/api/binders/` | Create binder |
| PUT | `/api/binders/{binder_id}` | Update binder |
| POST | `/api/binders/{binder_id}/convert-to-collection` | Atomically convert a Planned Binder to a physical Binder |
| POST | `/api/binders/{binder_id}/convert-to-wishlist` | Convert a physical Binder to a Planned Binder and release allocations |
| DELETE | `/api/binders/{binder_id}` | Delete binder |
| GET | `/api/binders/{binder_id}/cards` | Binder cards |
| GET | `/api/binders/{binder_id}/optimize-prints` | Equivalent-print optimization preview |
| POST | `/api/binders/{binder_id}/optimize-prints` | Apply equivalent-print optimization |
| POST | `/api/binders/{binder_id}/cards` | Add card to binder |
| POST | `/api/binders/{binder_id}/collection-items` | Add owned collection item to binder |
| POST | `/api/binders/add-owned-set` | Create a Card List populated from an owned set |
| POST | `/api/binders/{binder_id}/add-owned-set` | Add owned cards from a set to an existing Card List |
| PUT | `/api/binders/{binder_id}/entries/{binder_card_id}` | Update binder entry quantity |
| GET | `/api/binders/{binder_id}/entries/{binder_card_id}/equivalent-prints` | List equivalent prints for an entry |
| PUT | `/api/binders/{binder_id}/entries/{binder_card_id}/card` | Switch an entry to an equivalent print |
| POST | `/api/binders/{binder_id}/entries/{binder_card_id}/wishlist` | Add the entry's needed copies to the global Wishlist |
| POST | `/api/binders/{binder_id}/wishlist` | Add all missing planned-list copies to the global Wishlist |
| GET | `/api/binders/{binder_id}/export-csv` | Binder CSV export |
| POST | `/api/binders/{binder_id}/import-csv` | Binder CSV import |
| DELETE | `/api/binders/{binder_id}/entries/{binder_card_id}` | Remove binder entry |
| DELETE | `/api/binders/{binder_id}/cards/{card_id}` | Remove card from binder |

#### Effect-mapped printing details

The authoritative contract is [Published effects and Printing details](HOLO_EFFECT_SELECTION.md).
The contribution API owns published availability for each exact card, language and
canonical finish. The app owns global tag meanings and supported renderers. There
is no per-card compatibility registry or bundled runtime asset-binding catalogue.

`GET /api/collection/printing-detail-options` requires `card_id`, `lang` and
`variant`. It returns only API-published, supported options with `key`, `value`,
`name` and `foil_profile`. An empty result means no published options in a valid
catalogue snapshot. Unknown availability returns HTTP 503. Discovery is cached;
see the contract for refresh and offline behavior.

Global meanings are `@holo/cosmos` → `cosmos`, `@holo/striped` → `swholo`, and
`@holo/reverse-standard` → `reverse`, independent of card or language. With no
selected mapped tag, one published effect is automatic and several leave animation
off. A selected tag requests only its exact published profile. Advanced Holo only
controls displaying the animation; canonical pricing variants do not change.

Use stable mapped values in the existing collection `printing_details` array,
alongside custom tags. Only one mapped value is allowed per entry. Display text
alone never creates a mapping. Incompatible writes return HTTP 422; unavailable
catalogue validation returns HTTP 503. Neither case silently changes saved tags.
Mapped tags cannot be renamed through tag management.

Collection and snapshot responses retain stable values and `effect_key`.
`printing_effect` is a compatibility selection hint, not an asset catalogue or
publication guarantee. It no longer carries bundled candidate keys or fingerprints.
Consumers resolve and verify exact base, manifest, version, role and asset hashes
from the publisher. CSV round trips preserve values, not decorated labels.
Existing custom names and quantities are not migrated.

Collection and binder CSV exports prefix formula-like text with an apostrophe,
including full-width formula prefixes used by some spreadsheet locales. Numeric
quantities and prices remain numeric. Binder CSV import removes one export guard;
original apostrophes in app-exported values are escaped so they survive a round
trip. An externally authored apostrophe before formula-like text is inherently
ambiguous and is interpreted using this export convention.

Spreadsheet import settings vary. Excel can remove protective escaping when a CSV
is saved and reopened, so this is not a guarantee against formula execution in
every spreadsheet workflow. Import untrusted CSV columns explicitly as text and
keep the original download for app re-import. See [OWASP CSV Injection](https://owasp.org/www-community/attacks/CSV_Injection).

Source and normalization research remains historical evidence under `docs/`.
`docs/historical/printing_treatment_bindings.json` preserves the old binding file;
its former generator is retired as a runtime workflow. New cards using existing
renderer types are published through the contribution workflow without adding app
card IDs, per-language mappings or bundled fingerprints.

`GET /api/collection/` supports `printing_detail=<value>` for an exact detail,
`printing_detail_status=custom` for entries containing at least one unmapped
custom tag, and `printing_detail_status=unselected` for entries with a compatible
mapped treatment but none selected. These filters and all tag operations are
independent of the user's Advanced Holo rendering preference. No separate review
or replacement endpoint is introduced.


### Decks

Decks are backed by the shared Binder/Card List tables; these compatibility
routes expose Deck-specific validation, allocation, comparison, and probability
responses.

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/decks/` | List the current user's Planned and Real Decks |
| POST | `/api/decks/` | Create a 20-, 40-, or 60-card Deck |
| GET | `/api/decks/compare` | Compare two Decks and their probability analysis |
| POST | `/api/decks/{deck_id}/duplicate` | Duplicate as a new Planned Deck without physical allocations |
| POST | `/api/decks/{deck_id}/convert-to-real` | Atomically reserve every required owned copy |
| POST | `/api/decks/{deck_id}/convert-to-planned` | Release allocations and retain the planned quantities |
| GET | `/api/decks/{deck_id}` | Deck detail with validation, composition, shortages, and allocations |
| GET | `/api/decks/{deck_id}/probability` | Opening hand/draw/prize probability analysis |
| PATCH | `/api/decks/{deck_id}` | Update Deck metadata or its individual public-sharing opt-in |
| DELETE | `/api/decks/{deck_id}` | Delete Deck and release allocations |
| POST | `/api/decks/{deck_id}/entries` | Add/increment a planned card entry |
| PATCH | `/api/decks/{deck_id}/entries/{entry_id}` | Update required quantity |
| DELETE | `/api/decks/{deck_id}/entries/{entry_id}` | Remove planned entry |

### Dashboard, Analytics, Social, Community

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/dashboard/` | Dashboard summary; `top_cards` ranks by the selected per-card price, not quantity-weighted holdings value |
| GET | `/api/analytics/duplicates` | Duplicate cards |
| GET | `/api/analytics/top-movers` | Price movers |
| GET | `/api/analytics/rarity-stats` | Rarity distribution |
| GET | `/api/analytics/trades-summary` | Aggregate trade counts, totals, and deltas |
| GET | `/api/analytics/investment-tracker` | Portfolio history |
| GET | `/api/analytics/species-duplicates` | Owner-scoped species with at least two distinct language-specific printings; accepts `price_field` and returns printing quantities, weighted unit prices, values and owner-photo flags |
| GET | `/api/analytics/new-sets` | Analytics new sets |
| GET | `/api/social/leaderboard` | Multi-user leaderboard; rows carry value, P&L and role, not purchase-cost totals. Retained P&L statistics can still allow spending to be inferred. |
| GET | `/api/social/compare/{user_id}` | Multi-user comparison; same per-user stats as the leaderboard |
| GET | `/api/social/achievements/{user_id}` | Achievement progress |
| GET | `/api/github/contributors` | Public GitHub contributors feed |
| GET | `/api/community/supporters` | Fresh, strictly validated public supporter registry projection; returns `503` with `Cache-Control: no-store` on any upstream or validation failure |
| GET | `/api/github/rescue-donations` | Rescue donation total from `RESCUE_DONATIONS.csv` |

Dashboard `top_cards[].display_price` is the price of one copy using the requested
`price_field` and owned variant. `quantity` and the existing `total_value` (unit
price multiplied by quantity) remain available to API clients. Portfolio totals
continue to include all owned copies; only the top-card ranking uses unit prices.

`/api/analytics/species-duplicates` counts distinct language-specific cards,
not separate condition/variant collection entries: their quantities and values
are combined. English and German copies of the same card count as two printings.
This differs from identity-based Pokédex completion. Multi-species cards count
under each depicted species; the summary counts each distinct printing once.
Species sort by printing count, then value, then dex number; printings sort by
value, set, name and card ID. Trainers without species and custom cards are not
included in these species statistics, but remain reachable in Collection.

### Pokédex, Profiles, and Public Sharing

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/pokedex` | Grouped or exact-form completion overview with generation/status/search/form filters |
| GET | `/api/pokedex/directory` | Original contributor API: `{ species: [...] }`, using the same static catalogue without per-user ownership |
| GET | `/api/pokedex/species` | Authenticated static species directory reused by Collection; includes localized names and no ownership data |
| GET | `/api/pokedex/{entry_id}` | One species/form with ownership, related forms, and printing summary |
| GET | `/api/pokedex/images/{kind}/{entry_id}.png` | Cached `sprites` or `artwork` image, including form artwork |
| GET | `/api/profile/` | Current user's public-profile, value, and Wishlist-visibility preferences and handle |
| PUT | `/api/profile/` | Publish/unpublish profile, control values, and select Private, Trade matches, or Public Wishlist visibility |
| GET | `/api/public/profiles` | Anonymous directory of published profiles |
| GET | `/api/public/profiles/{handle}` | Anonymous published profile summary |
| GET | `/api/public/profiles/{handle}/binders/{binder_id}` | Anonymous shared collection Binder |
| GET | `/api/public/profiles/{handle}/wishlist` | Anonymous safe Wishlist projection with search, filters, sorting, and pagination |
| GET | `/api/public/profiles/{handle}/decks/{deck_id}` | Anonymous safe Planned or Real Deck projection |
| GET | `/api/public/profiles/{handle}/decks/{deck_id}/probability` | Anonymous probability analysis for a shared Deck |

### Products, Export, Backup, Sync, Settings

| Method | Path | Notes |
|--------|------|-------|
| GET | `/api/products/types` | Product type suggestions |
| GET | `/api/products/` | Product list |
| POST | `/api/products/` | Create product |
| POST | `/api/products/batch` | Create up to 200 product records in one batch |
| PUT | `/api/products/lifecycle/bulk` | Change sealed/opened state for multiple products |
| PUT | `/api/products/{product_id}` | Update product |
| DELETE | `/api/products/{product_id}` | Delete product |
| GET | `/api/products/summary` | Product summary |
| GET | `/api/products/{product_id}` | Product detail |
| POST | `/api/products/{product_id}/cards` | Link collection cards to product |
| POST | `/api/products/{product_id}/cards/bulk` | Link up to 200 collection-card selections atomically |
| DELETE | `/api/products/{product_id}/cards/{product_card_id}` | Unlink product card |
| POST | `/api/products/{product_id}/cards/{product_card_id}/sell` | Record product-card sale |
| POST | `/api/products/{product_id}/ledger` | Add product ledger entry |
| GET | `/api/trades/` | Current user's trade journal |
| GET | `/api/trades/{trade_id}` | Trade detail with immutable item snapshots |
| POST | `/api/trades/value` | Preview incoming/outgoing card values |
| POST | `/api/trades/` | Create a trade and apply inventory changes atomically |
| PUT | `/api/trades/{trade_id}` | Safely reverse and reapply an editable trade |
| GET | `/api/export/csv` | CSV export |
| GET | `/api/export/pdf` | PDF export |
| GET | `/api/backup/download` | Admin-only SQL backup |
| POST | `/api/backup/restore` | Admin-only SQL restore |
| POST | `/api/backup/clear-image-cache` | Admin-only image cache clear |
| POST | `/api/sync/` | Admin-only full sync |
| POST | `/api/sync/prices` | Admin-only small price sync |
| POST | `/api/sync/prices/all` | Admin-only forced price sync for all tracked cards |
| POST | `/api/sync/reschedule-full` | Admin-only; reschedule full sync to an allowed day interval (defaults to 5 days) |
| POST | `/api/sync/reschedule-prices` | Admin-only; requires an explicit allowed minute interval |
| GET | `/api/sync/status` | Sync status and history |
| GET | `/api/images/card/{card_id}/{size}` | Card image proxy/cache |
| GET | `/api/images/card-override/{override_id}` | Owner-authenticated, private proxy/cache for a personal card image fallback |
| GET | `/api/images/set/{set_id}/{image_type}` | Set logo/symbol proxy/cache |
| GET | `/api/images/product/{product_id}` | Token-gated, size-limited proxy for a validated product image |
| GET | `/api/settings/` | Effective settings for current user |
| GET | `/api/settings/scanner` | Typed provider/model readiness for the current user |
| PUT | `/api/settings/scanner` | Save an already-verified scanner configuration or remove a key |
| POST | `/api/settings/scanner/test` | Two-image capability test with optional atomic save |
| GET | `/api/settings/whattrack` | Whether the current user has saved a WhatTrack key; never the key itself |
| PUT | `/api/settings/whattrack` | Check a WhatTrack key and save it for the current user |
| DELETE | `/api/settings/whattrack` | Remove the current user's WhatTrack key |
| GET | `/api/settings/tcgdex-languages` | Supported TCGdex language metadata |
| GET | `/api/settings/tcgdex-filter-languages` | Languages currently available for catalogue filtering |
| GET | `/api/settings/currencies` | Authenticated Frankfurter currency metadata from the installation cache |
| PUT | `/api/settings/` | Update settings |
| GET | `/api/settings/debug-log` | Admin-only debug log download |
| DELETE | `/api/settings/scan-diagnostics` | Delete all persisted scanner diagnostics for the current user |
| DELETE | `/api/settings/card-photos` | Delete all private collection-card photos for the current user |
| GET | `/api/settings/telegram_status` | Whether Telegram is configured for current user |
| GET | `/api/settings/exchange-rate` | Public read-only EUR/USD-base quote from the installation cache, with provider date and stale status |
| GET | `/api/settings/{key}` | Get one setting |
| POST | `/api/settings/{key}` | Set one setting |
| GET | `/api/health` | Unauthenticated service-health probe |

## Image caching

The database image cache remains the source of downloaded artwork. Public card
artwork and set logos/symbols also use the frontend's bounded Nginx disk cache
(up to 1 GiB, discarded with the frontend container). Repeated requests can be
served without transferring the image from the backend again.

These routes are mutable, not content-addressed browser URLs. Public catalogue
artwork and set logos/symbols keep
`public, max-age=0, s-maxage=60, must-revalidate`: browsers revalidate their
copies, while shared caches (the Nginx proxy) may reuse them for 60 seconds.
The database cache key includes the source URL, but the browser URL does not,
so changing the database key alone cannot invalidate a fresh browser copy. Existing browser entries
created by older releases retain their original expiry. ETags are SHA-256 hashes
of the actual image bytes, so clearing/refilling the database image cache cannot
incorrectly validate changed bytes just because the source URL stayed the same.
Set image cache keys include the selected source URL, including English fallback
URLs.

### Late catalogue artwork

A separate artwork-only job checks up to 40 sets every six hours, beginning
three minutes after startup. It does not change the full-sync or price-sync
schedule. Sets containing owned or wanted cards are checked first. Repeated
checks without new artwork back off for 3, 7, 14, 30 and then 90 days; a manual
recheck bypasses this waiting period, not the 40-set limit.

The sweep fills missing small/large official image URLs without changing prices
or other card metadata. Existing native image URLs are preserved. For a partial
cross-language fallback, newly available native artwork replaces both URLs and
clears the fallback marker so the pair has consistent provenance. Discovering
URLs is separate from downloading cached image bytes or saving artwork offline
on a device.

Administrators can read `GET /api/sync/artwork-status` and queue
`POST /api/sync/artwork-recheck` with an optional JSON body
`{"setIds": ["sv1_en"], "limit": 40}`. `setIds` accepts at most 40 nonempty string
IDs of up to 200 characters; `limit` must be an integer from 1 through 40.
The response contains a run ID. Settings follows that exact run's result,
including partial failures, rather than estimating success from global counts.
Run reservations and the latest run snapshot are process-local and are lost on
restart; they are not a durable queue or distributed lock. An unknown result is
reported as uncertain, not successful.

The settings API accepts `artwork_sweep_interval_hours` from 1 through 8760 and
`artwork_sweep_batch_size` from 1 through 40. Invalid stored values fall back to
six hours and 40 sets. These settings are independent of existing sync settings.

A first view of uncached artwork waits for the upstream TCGdex transfer, so the
collection can warm its artwork in the background:
`services/card_artwork.py` owns the shared key/fetch/store path (used by the
proxy and the warmer), adding a card to the collection queues a background warm
of its large artwork, and `python -m scripts.warm_collection_artwork` pre-fills
every distinct card in the collection (re-runnable, bounded concurrency,
`--dry-run`).

Manual cards and custom fallback artwork use `private, no-store`. Missing card
redirects and set placeholders use `no-store`, so a temporary failure does not
hide artwork that becomes available later. Fingerprints, token-gated product
images and private collection photos never use the shared proxy image cache.
Requests carrying authorization, cookies, explicit cache controls or a retry
parameter bypass it too. Expired entries are not served when revalidation fails.
The existing product-token and private-photo authorization rules are unchanged.

For a disposable integration check, run
`python scripts/test-image-proxy-cache.py --bind 0.0.0.0 --proxy-url http://frontend`
on an isolated network where its synthetic upstream is reachable as
`backend:8000` and the frontend uses the candidate `frontend/nginx.conf`. Publish
no host ports and mount no production data. The check counts upstream requests,
verifies conditional responses, private-route exclusions, expiry, fallback
recovery and security headers. It does not measure production traffic.

## Currency data and offline conversion

Frankfurter currency metadata and rates are stored in global, per-installation
`currency_metadata` and `currency_rates` tables. Rate rows are keyed by base and
quote currency and include the provider's observation date and the time they were
synced. The backend refreshes a stale base-rate set when a conversion is requested;
metadata is refreshed daily. Each response marks a cached rate/list as stale when
its refresh window has passed and the provider could not be reached.

The rate feed can also contain assets with longer codes, such as `AAVE` or
`USDT`. The backend skips quotes outside its three-letter currency format so
those records do not block valid currency conversions. A response with no
supported quotes is rejected; invalid dates, rates, duplicate supported quotes,
and inconsistent bases still fail validation. This does not expand the currency
codes accepted by the API.

The frontend requests both EUR-based and USD-based rate sets for the selected
currency. Collection, wishlist, analytics, public binder/profile values, exports,
and Telegram use the selected currency. If a conversion has never been synced, the
API returns unavailable rather than relabeling an EUR or USD amount as the selected
currency. A new offline installation therefore needs one successful sync before it
can convert to currencies other than its native price currencies. The database cache
is local to each self-hosted installation; it is not shared between installations.

The exchange-rate endpoint is public read-only so anonymous public-profile views can
use the same cache; it accepts only EUR or USD bases, which are the price sources
used by the app. The currency metadata endpoint remains authenticated. Neither
endpoint exposes user settings or collection data.

## Models

### `Card`

- Composite primary key: `{tcg_card_id}_{lang}`, for example `sv1-1_de`
- `tcg_card_id` stores the original TCGdex card id
- `set_id` stores the original TCGdex set id, not the composite set row id
- `rarity` is read-only API data
- Variant availability is represented by boolean flags:
  - `variants_normal`
  - `variants_reverse`
  - `variants_holo`
  - `variants_first_edition`

### `CollectionItem`

- Stores user-owned copies of cards
- Active fields: `card_id`, `user_id`, `quantity`, `condition`, `variant`, `purchase_price`, `lang`
- Variant values are now the physical print variants only: `Normal`, `Holo`, `Reverse Holo`, `First Edition`
- The old grading UI is gone; the database migration history still contains a legacy `grade` column, but it is not part of the current ORM model or API schema
- Existing rows are grouped by user, card, variant, language, condition,
  purchase price, and normalized printing-detail tag set when cards are added
  through the API
- `printing_detail_tags` adds reusable owner-scoped descriptors without expanding
  the fixed physical-variant enum

### `CollectionCardPhoto` and `PrintingDetailTag`

- `CollectionCardPhoto` stores one private image per `user_id + card_id`; all
  grouped collection rows for that card identity share it
- Photo bytes are returned only through authenticated collection endpoints and
  never written to the globally visible catalogue-card image cache
- `PrintingDetailTag` is unique per user after Unicode normalization and a
  fixed digest key
- The same tag may be associated with collection items, product cards, product
  ledger entries, and trade items

### `Binder` / `BinderCard`

- `binder_type` is `collection`, `wishlist`, `deck`, or `physical_deck`
- Planned rows store `card_id + required_quantity`; physical rows add an exact
  `collection_item_id`
- `target_size`, when present, is 20, 40, or 60
- `is_public` applies to collection Binders and Decks exposed through public profiles
- Allocation services enforce one shared owned-copy capacity across physical
  Binders and Real Decks

### Public sharing boundary

- `User.wishlist_visibility` is constrained to `private`, `trade_matches`, or
  `public`; migrations normalize every existing row to `private`
- anonymous serializers query catalogue cards directly and exclude Wishlist
  alert state, notification history, collection ownership, physical allocation,
  purchase, condition, private-photo, and internal-row data
- private custom cards are excluded from public Wishlists and block Deck sharing
- every successful anonymous response requires the global feature, a live public
  owner profile, and the relevant Wishlist or Card List opt-in; responses require
  cache revalidation so revocation takes effect immediately

### Products and trades

- `ProductPurchase` tracks batch, image/Cardmarket links, notes, and lifecycle
  state (`sealed`, `opened`, `sold`, or `review`)
- `ProductCard` links opened-product contents to source collection rows while
  retaining initial, active, and sold quantities
- `ProductLedgerEntry` preserves realized sales, gains, adjustments, and trade
  outflow history even if an active collection row is later removed
- `Trade` records partner/date/notes, cash-adjusted incoming/outgoing values,
  and value delta
- `TradeItem` stores direction and a card/condition/variant/language/printing
  snapshot plus provenance used to safely edit newer trades

### `User`

- Fields include `role`, `avatar_id`, and `must_change_password`; `hashed_password`
  may be null for accounts provisioned through OIDC-only sign-in
- `must_change_password` is returned by auth responses and enforced by the frontend after login

### OIDC identity and transaction models

- `OidcIdentity` maps one exact `(issuer, subject)` pair to a local user; both
  issuer/subject and issuer/user pairs are unique.
- `OidcAuthTransaction` stores browser-bound, one-use authorization/handoff
  state, keyed digests and encrypted transient values. Expired and invalidated
  flows are cleaned up independently of user-owned collection data.

### `Setting`

- Global key/value table
- Used for admin-only settings such as sync cadence and auth mode

### `UserSetting`

- Per-user key/value table
- Used for isolated user preferences and secrets
- Unique constraint: `user_id + key`

### Other Core Models

- `Set`
- `WishlistItem`
- `PriceHistory`
- `PortfolioSnapshot`
- `SyncLog`
- `ImageCache`
- `CustomCardMatch`
- `ScanJob` / `ScanJobItem` / `ScanQueueUserState`
- `IdempotencyKey` (replayable `Idempotency-Key` results; see [Idempotency](#idempotency))
- `PushSubscription` (Web Push subscriptions, one row per device; see [Web push](#web-push))
- `GeminiQuotaState` / `ScannerProviderLimitState`

## Settings Scope

The API in `backend/api/settings.py` routes `ADMIN_ONLY_KEYS` to the global store and other preferences to the authenticated user's `UserSetting` rows. Dedicated scanner settings must use their atomic configuration endpoint; this is not a fixed per-user key allowlist. Examples of each scope:

- Per-user settings
  - `language`
  - `currency`
  - `price_primary`
  - `price_display`
  - `telegram_bot_token`
  - `telegram_chat_id`
  - `telegram_enabled`
  - `price_alerts_enabled`
  - `price_alert_threshold`
  - `gemini_api_key`
  - `openai_api_key`
  - `anthropic_api_key`
  - `whattrack_api_key` (dedicated endpoint only, never returned)
  - provider-specific scanner provider/model settings managed by the dedicated scanner endpoint
  - `scan_diagnostics_enabled`
  - `prefer_own_card_photos`
  - `set_overview_filters`
  - `hidden_set_ids`
  - `portfolio_display_mode`
  - provider-specific request timeouts, custom-model selections, capability
    proofs, and optional Gemini fallback preference
  - `trainer_name`
- `ADMIN_ONLY_KEYS`
  - `full_sync_interval_days`
  - `price_sync_interval_minutes`
  - `multi_user_mode`
  - `tcgdex_sync_languages`
  - `debug_mode`
  - `cross_language_price_fallback`
  - `cross_language_image_fallback`
  - `tcgdex_digital_sets_enabled`
  - `public_profiles_enabled`

Important behavior:

- Each user only reads and writes their own `UserSetting` rows
- Admin-only settings are stored globally in `settings`
- Recurring automatic syncs include a full sync cadence and a separate small price sync cadence. The full-sync due time is derived from the last successful run recorded in `sync_log`, not from process start, so a restart or container recreate cannot postpone it.
- An overdue full sync, or one without successful history, is scheduled one minute after startup. Successful scheduled runs re-arm from their recorded finish time. Failed or blocked attempts, including temporarily unreadable history, retry after one hour; manual full syncs still bypass the cadence check and retain the existing overlap guard.
- Startup can mark full-sync history rows older than six hours as failed only on PostgreSQL and only after acquiring the existing full-sync advisory lock. Cleanup retains that lock through its commit, so it cannot rewrite an active lock-owning sync or race a new one. If lock ownership cannot be established, including on SQLite, history is left unchanged. This assumes every full-sync worker uses the existing execution-lock protocol; mixed-version workers without that protocol are not supported by this cleanup.
- `tcgdex_sync_languages` is seeded from `TCGDEX_SYNC_LANGUAGES` only when the row does not exist yet; afterward the DB value is authoritative. Empty or invalid env values safely fall back to `en,de`. The env value `all` expands to every supported TCGdex language during first bootstrap.
- Supported TCGdex sync language codes are centralized in `services/tcgdex_languages.py`. Optional extra languages are `fr`, `es`, `es-mx`, `it`, `pt`, `pt-br`, `pt-pt`, `nl`, `pl`, `ru`, `ja`, `ko`, `zh-tw`, `id`, `th`, and `zh-cn` in addition to the default `en,de`.
- English is the preferred cross-language fallback source for missing data, images, and prices by exact TCGdex ID. The backend does not guess English replacements by card name for regional-only cards.
- Admin users can receive fallback values from env vars for Telegram and Gemini. An environment-provided Telegram bot token or chat ID is never returned by `GET /api/settings`: the response reports `telegram_bot_token_source` / `telegram_chat_id_source` as `environment`.
- Telegram credential precedence for administrators: any non-empty stored value overrides the environment, including legacy rows without an origin marker. Clearing a field explicitly restores its environment fallback. Each field reports its active source as `user` or `environment`; a stored value identical to the current server credential is also withheld from responses, without changing its source or effective value. Trainer accounts never use the administrator's environment credentials.
- `recognize.py` intentionally reads Gemini only from the current user's `UserSetting`; there is no cross-user fallback
- `scan_diagnostics_enabled` is off by default and is effective only when the server configures `SCAN_TRACE_DIR`


### Updating an existing Telegram configuration

This update does not rotate credentials, erase existing stored values on upgrade, or change notification schedules. Existing installations retain their effective stored credentials:

- If Telegram is configured only in Settings, the stored token and chat ID continue to work. Trainer accounts continue to use only their own settings.
- If a field has no stored override and is configured in the server environment, it stays empty and shows **Set by server environment**. The backend still uses those credentials to send notifications. Do not copy them into the browser merely to populate the fields.
- Existing stored values remain **Personal setting** overrides, even without an origin marker: startup copies and deliberate personal settings cannot reliably be distinguished. For example, stored token A and environment token B continue to select A. Changing `.env` alone does not replace A. Select **Use server configuration** separately for the token and chat ID to clear each override and use the environment. If the matching server variable is absent, that field becomes unconfigured. Check that the selected token and chat ID belong together, particularly when switching only one field. New environment credentials are not copied into the database.
- After updating, check the selected configuration and configured indicator in Settings, then confirm the next expected Telegram notification reaches the intended chat. If delivery fails, check whether token and chat ID come from the intended sources; save the intended personal values or explicitly select server configuration. Recreating the backend container with `docker compose up -d` applies changed environment configuration; `docker compose restart` does not. Re-entering the previous personal values restores that source selection, without a database reset. Telegram is optional; a delivery failure does not block collection access. No database or volume reset is required.
- If a token may already have appeared in earlier container or debug logs, rotate it through Telegram's @BotFather and update its authoritative source. This patch cannot remove copies from old logs, backups or disconnected browser profiles. Old local settings caches are scrubbed when that browser runs the updated app. An application rollback does not undo a token rotation; keep the replacement credential in the matching configuration.

## Sync & Backup Behavior

### Sync

- `/api/sync/`, `/api/sync/prices`, and `/api/sync/prices/all` enforce admin access
- `/api/sync/` runs the full TCGdex set/card sync using the configured `tcgdex_sync_languages`
- `/api/sync/prices` runs the small tracked-card price sync
- `/api/sync/prices/all` force-refreshes prices for all tracked cards
- Sync status returns current flags plus the last 10 sync log rows
- Full sync and price sync can be rescheduled through dedicated endpoints; both require admin access
- New interval writes share validation in `services/sync_intervals.py`: full sync every `1`, `2`, `3`, `5`, `7`, `14` or `30` days, and price sync every `30`, `60`, `120`, `180`, `360`, `720` or `1440` minutes. This covers the Settings dropdown options and preserves the existing `30`-minute price default.
- `POST /api/sync/reschedule-prices` requires an explicit allowed `interval_minutes`; an omitted value or one outside the set returns `422` and changes nothing. `POST /api/sync/reschedule-full` keeps its documented `5`-day default when `interval_days` is omitted.
- The scheduler preserves existing custom whole-number cadences, such as `90` minutes or `10` days, provided they are at least `30` minutes or `1` day and fit the supported datetime range. Invalid stored values fall back to `30` minutes or `5` days with a warning, without rewriting the saved setting. This prevents zero becoming a one-second interval without making a valid slower custom schedule run more often.

### Selective Backup

`GET /api/backup/download` accepts `include` as a comma-separated query param.

Supported groups:

- `full`
- `collection`
- `users`
- `cards`
- `products`
- `system`
- `images`

Current table mapping:

- `collection`: `collection`, `wishlist`, `binders`, `binder_cards`,
  `printing_detail_tags`, `collection_printing_detail_tags`
- `users`: `users`, `user_settings`, `settings`, `printing_detail_tags`
- `cards`: `cards`, `sets`, `price_history`, `custom_card_matches`
- `products`: `product_purchases`, `product_cards`, `product_ledger_entries`,
  `portfolio_snapshots`, `printing_detail_tags`,
  `product_card_printing_detail_tags`, `product_ledger_printing_detail_tags`
- `system`: `sync_log`
- `images`: `image_cache`

If `include=full`, image cache is excluded unless `images` is also explicitly included.

Use `full` for disaster recovery. Selective mappings are targeted export groups,
not guaranteed standalone restore sets: they may depend on rows in another
group and currently do not include every independent newer table, including
trades, trade-item tag associations, private collection-card photos, and scan
queue/provider state. A full dump includes those database tables. Scanner trace
and queued-photo files remain filesystem data and are not part of SQL backups.

### Manual restore

`POST /api/backup/restore` accepts only a non-empty `.sql` upload, streams it to
a temporary file, and invokes `psql` with `ON_ERROR_STOP=1`, `--no-psqlrc`, and
`--single-transaction`. Any SQL error rolls back the whole restore. The
temporary file is removed whether the operation succeeds or fails. After a
successful restore the endpoint also deletes every row in `idempotency_keys`
(best effort): an older dump would otherwise leave keys whose business rows no
longer exist, and replaying one would silently drop the add. After a manual
`psql` restore run `DELETE FROM idempotency_keys;`. The table is not part of
the selective backup groups but is included in full dumps.

### Automatic Pre-upgrade Backup

The backend image installs PostgreSQL 18 client tools so `pg_dump` can back up the default PostgreSQL 18 service and newer external PostgreSQL 18 servers. PostgreSQL requires `pg_dump` to be at least as new as the server major version.

`backend/services/pre_upgrade_backup.py` runs before `init_db()` startup migrations.

Behavior:

- Reads the current app version from `VERSION` through `backend/main.py`.
- Reads `settings.last_successful_app_version` from the existing database.
- Skips fresh installs where the `settings` table does not exist yet.
- Creates a full SQL dump in `/app/backups` when an existing install starts on a new version.
- Uses filenames like `pre_upgrade_1.17.0_to_1.18.0_20260526_010500.sql`.
- Records `last_successful_app_version` only after startup initialization succeeds.
- Retains the newest `PRE_UPGRADE_BACKUP_KEEP` automatic backups, default `10`, minimum `1`.
- Writes dumps to a temporary filename first, then atomically renames after a successful non-empty `pg_dump` so partial files are not treated as valid backups.

Environment controls:

- `PRE_UPGRADE_BACKUP_ENABLED`, default `true`
- `PRE_UPGRADE_BACKUP_REQUIRED`, default `true`; when true, startup fails before migrations if `pg_dump` fails
- `PRE_UPGRADE_BACKUP_KEEP`, default `10`, minimum `1`

## Scanner Notes

`backend/api/recognize.py`, `backend/api/scan_jobs.py`, and `backend/services/scan_queue.py` implement the persistent background queue used by the unified scanner. The direct single-card recognition endpoint remains available for API compatibility:

1. Uploads are bounded, sanitized, orientation-normalized JPEGs with metadata removed.
2. Two-to-four batch-eligible photos share one indexed composite provider request. Any missing or uncertain position is retried from its original individual photo.
3. The selected provider extracts name, split local/total collector number, printed set code, regulation mark, type, HP, language, and artist; uncertain small text stays `null`.
4. Candidates are found by querying the locally synced `cards` table and ranked deterministically by local number, language, printed total, set code, regulation mark, artist, and HP. Missing evidence is neutral and contradictions are negative. Broad substring rows from either the local catalogue or live TCGdex are retained only when their complete names match after accent, case, and whitespace normalization, so an unrelated containing name or different card suffix cannot become a confident number match. A (language, name) search pair falls back to one live TCGdex call (`_api_search_fallback` in `backend/api/recognize.py`) when it has no name-compatible local rows, or when a collector number was recognized but none of those rows has that number. The second condition matters when a newly released printing reuses an existing card name before the local sync reaches it. The fallback result is used for that one scan only and is never persisted to `cards`. When every required live fallback is unavailable and no local candidate exists, the scan reports a transient catalogue outage instead of a false "no matches" result. Queued scans save the parsed vision result before matching and reuse it for catalogue-outage retries, so recovery does not repeat the paid extraction. Scan traces tag each search-pair result's `source` as `local` or `api_fallback`, and cached retries mark the extraction source as `queue_cache`.
5. If metadata is inconclusive, conservative pHash can accept a close, clearly separated visual winner without another provider call. It never overrides known contradictions.
6. Individual scans may use the same provider's visual comparison when pHash abstains; composite scans fall back to individual recognition instead.
7. Queue results remain reviewable after restarts. Confirming and adding a
   candidate uses one row-locked database transaction so concurrent tabs cannot
   increment the collection twice. The frontend retains the source Blob before
   that request; when no catalogue/custom artwork exists, it uploads the Blob
   afterward as a best-effort authenticated collection-card photo. Failure does
   not undo the collection add. Confirming/dismissing deletes the queued photo.
   Unreviewed jobs expire after 14 days.

Provider error handling:

- Gemini, Anthropic and OpenAI-compatible providers share the queue contract while retaining provider-specific request formats
- Permanent authentication, billing, model, and request errors stop immediately with fixed actionable messages; arbitrary upstream prose is not returned, logged, or persisted
- Transient provider failures are retried with bounded backoff
- Machine-readable daily-quota `429` responses are separated from short-term limits
- Provider `Retry-After` or `google.rpc.RetryInfo` delays are used exactly when supplied; missing daily delays fall back to one hour and later six-hour intervals
- Quota state is shared by an API-key fingerprint, so concurrent requests using the same key observe one block while different keys stay independent
- Quota retries do not consume the three recognition attempts
- Invalid API keys get a dedicated user-facing message
- Provider defaults and approved models are administrator-controlled; normal users select only enabled choices, while administrators may test an Advanced custom model
- Retired or unavailable models return a fixed model-unavailable message without reflecting provider text
- Temporary Gemini outages are returned clearly instead of leaking as generic backend `500` errors
- Gemini requests send the API key via header instead of the request URL

Additional matching behavior:

- Name suffixes like `EX`, `GX`, `V`, `VMAX`, `VSTAR`, `TAG TEAM`, `BREAK`, and `LV.X` are stripped before search
- Search may fall back from detected card language to English
- Result payload includes recognized metadata and candidate matches, each flagged with `printed_total_mismatch` when its printed set total contradicts the recognized card (the same signal the ranker already uses to demote it)
- `backend/services/scan_candidate_images.py` caches each unresolved review's full-resolution candidate artwork in the shared `ImageCache` table (see `backend/api/images.py`); `match_card_info` fires a bounded, non-blocking prewarm of the top-ranked candidates so the review UI's first look is usually a local cache read. Fetches accept only image responses from the TCGdex HTTPS CDN, and this feature's cache entries are capped.

### Scanner diagnostics

`backend/services/scan_trace.py` is disabled unless `SCAN_TRACE_DIR` points to storage the backend can create and write. Availability alone does not collect data: each user must opt in with `scan_diagnostics_enabled=true`, which is off by default. `SCAN_TRACE_STORAGE_DIR` is the stable cleanup location; standard Docker Compose keeps it at `/app/data/scan-traces` even when new collection is disabled.

For opted-in attempts, one user-scoped JSON trace and sanitized JPEG are stored. Traces contain the selected provider and model, generic prompt, redacted provider response, parsed fields and usage, TCGdex searches, ranked candidates and rank keys, pHash distances, visual-verification response, final mechanism, and errors. Configured credentials are redacted before persistence and are never returned by the settings API.

When a queued candidate is confirmed, its TCGdex card id labels all stored attempts for that job item as ground truth. `backend/scripts/analyse_scan_traces.py` reports top-1 accuracy, retrieval/ranking misses, decision-mechanism performance, pHash outcomes, and optional field-null/failure details.

Turning consent off stops future capture and leaves existing traces unchanged. There is no automatic retention limit. `DELETE /api/settings/scan-diagnostics` is the explicit per-user deletion action; deleting an account revokes in-flight writes and removes its trace subtree as well. Trace directories use mode `0700` and JSON/JPEG files use `0600`. Diagnostics are not included in SQL backups because they are filesystem analysis data.

## Bulk removal

Authenticated owners can remove complete entries in one atomic request:

- `POST /api/collection/bulk-delete`
- `POST /api/binders/{binder_id}/entries/bulk-delete`
- `POST /api/decks/{deck_id}/entries/bulk-delete`

The JSON body is `{"item_ids": [12, 34]}`. IDs are collection-entry IDs for the
collection route and list-entry IDs for binder/deck routes, never catalogue card
IDs. Deck requests accept plan-entry IDs, not internal allocation-row IDs.
The list must contain 1–500 unique, strictly positive integer IDs; malformed,
duplicate or out-of-range inputs return 422.

Success returns `{"removed_ids": [12, 34], "removed_entries": 2, "removed_copies": 5}`.
Missing, foreign or wrong-list entries return 404 for the whole request. Collection
entries with physical-list allocations or active product links return 409. All
validation, deletes and cleanup share one commit; an error rolls everything back.

Collection removal uses the same protections as single-entry removal. Other
condition/variant entries for the same card remain, and an owner/card photo is
removed only when the owner's last matching entry disappears. Catalogue data,
other users and sold-product history remain intact. Binder/deck removal does not
delete owned collection entries or photos. Real-deck removal releases only the
selected plans' allocations; planned lists do not change owned quantities.
Each route retains the established per-user allocation lock and owner-scoped row
locks. Releasing a list and later removing collection entries are two separately
confirmed transactions, not one cross-view operation.

Tests: `python -m unittest discover -s tests -p test_bulk_removal.py` from
`backend/`. Set `BULK_REMOVAL_POSTGRES_URL` to an approved test database and run
`test_bulk_removal_postgres.py` to exercise the same contract plus a real lock
race. That suite creates and removes only a randomly named test schema.

## Bulk Collection Add

`POST /api/collection/bulk-add` accepts `BulkCollectionAddRequest` with multiple `CollectionItemCreate` items and returns `BulkCollectionAddResponse`:

- `added`: new collection rows created
- `updated`: existing matching rows whose quantity was incremented
- `failed`: items that could not be added
- `errors`: per-card error details

Each item is committed independently, so one invalid or unavailable card does not roll back the rest of the batch. Existing rows are matched by card, variant, language, and current user.

`bulk-add` and `import-csv` ignore the `Idempotency-Key` header (see below).

## Idempotency

Three append operations can be retried safely with an `Idempotency-Key` header, so a client that lost the response can resend the request without applying it twice:

| Route | Scope |
|---|---|
| `POST /api/collection/` | `collection.add` |
| `POST /api/wishlist/` | `wishlist.add` |
| `POST /api/cards/recognize/jobs` | `scan.enqueue` |

Every other route, including `bulk-add` and `import-csv`, ignores the header. Without the header the three routes behave exactly as before and never touch the `idempotency_keys` table.

**Headers.** `Idempotency-Key` is 16-64 characters of `A-Z a-z 0-9 _ -` (one pair of surrounding double quotes is stripped); a UUID works. `X-Expected-User-Id` is an optional integer; on the three routes a value that differs from the authenticated user is rejected with `409 wrong_account`, with or without a key. A replayed response carries `Idempotent-Replayed: true`.

**Semantics.** Results are deduplicated per `(user, key)`. The key row is written in the same database transaction as the business write, and only successful (2xx) results are stored, so a failed request leaves nothing behind and a retry runs again. A key is kept for 14 days (`KEY_TTL`); an expired key is treated as new, and the scheduler removes expired rows hourly. A key reused with a different scope or request fingerprint (the JSON body, or for scans the selection and the SHA-256 of each photo) is rejected. On PostgreSQL an advisory try-lock detects a duplicate that is still running without ever waiting.

| HTTP | `detail.code` | Meaning |
|---|---|---|
| 400 | `idempotency_key_invalid` | `Idempotency-Key` or `X-Expected-User-Id` is malformed |
| 409 | `idempotency_in_progress` | Another request holds the key (sets `Retry-After: 2`); retry shortly |
| 409 | `wrong_account` | `X-Expected-User-Id` does not match the token's user |
| 422 | `idempotency_key_reused` | Same key, different scope or payload |

FastAPI's own validation `422` keeps its array `detail`; the two are told apart by `detail.code`. A restore clears all stored keys (see Manual restore).

**Health.** `GET /api/health` also returns `version`, `api_level` (`1`) and `features` (`["idempotency-v1"]`, from `services/api_info.py`) so clients can tell whether the backend supports replays.

## Notifications

`backend/services/telegram.py` reads Telegram credentials and currency from that
user's `UserSetting` rows. Price alerts convert both the EUR market price and
threshold to the selected currency using the shared rate cache; if no rate has
ever been synced, both values are marked unavailable in the selected currency.

### Web push

Optional Web Push for wishlist price alerts, sent next to Telegram from `check_wishlist_alerts`. A push failure never stops Telegram or the alert loop. Design: [PWA_OFFLINE_DESIGN.md](PWA_OFFLINE_DESIGN.md) §6.7.

All routes need a signed-in user (`backend/api/push.py`, prefix `/api/push`):

| Route | Purpose |
|---|---|
| `GET /vapid-public-key` | `{"public_key": "<base64url P-256 point>"}` for `pushManager.subscribe` |
| `POST /subscribe` | Body `{endpoint, keys:{p256dh, auth}, user_agent?}`. Upserts by `endpoint` (re-assigns it to the caller, resets the failure count) and returns `{"id": n}` |
| `DELETE /subscribe` | Body `{endpoint}`. Removes only the caller's row. `204` |
| `POST /test` | Sends a test notification to the caller's devices: `{"sent": n, "removed": m}` |

- **Table** `push_subscriptions`: `user_id` (cascade on user delete), unique `endpoint`, `p256dh`, `auth`, `user_agent`, `created_at`, `last_seen_at`, `last_success_at`, `failure_count`.
- **SSRF allow-list.** The server POSTs to the stored endpoint, so `subscribe` accepts only `https` URLs up to 2048 characters on port 443 whose host is `fcm.googleapis.com` or ends in `.push.apple.com`, `.push.services.mozilla.com` or `.notify.windows.com`. IP literals, credentials and every other host return `422`.
- **Keys.** `VAPID_PRIVATE_KEY` (PEM, `
` escapes allowed) overrides the key file, which defaults to `/app/data/auth/vapid_private.pem` (`VAPID_PRIVATE_KEY_FILE` changes the path). Without either, a P-256 key is created once with mode `0600`. The stock `docker-compose.yml` does not pass these variables to the backend, so Compose installs use the key file (add them under `environment:` in an override if needed). `VAPID_SUBJECT` is the contact URL or `mailto:` sent to the push services (default: the project URL). The private key is never logged.
- **Payload.** At most 4096 bytes: only the card name and `/wishlist`, no prices or collection data; encrypted end to end.
- **Outcomes.** `404`/`410` delete the row; `403` is logged and kept; `429` is skipped; any other failure adds one to `failure_count` and the tenth deletes the row.
- **Dependency.** `pywebpush==2.5.0` (MPL-2.0, used unmodified).

## Migrations

- Migrations are raw SQL statements in `backend/database.py`
- They are idempotent and run on startup
- OIDC identity/password and transaction-schema migrations run outside the legacy
  migration loop that tolerates old statements, only when an OIDC provider is
  configured, and fail startup if schema verification fails
- Automatic pre-upgrade backups run before `init_db()` migrations on existing installs when the app version changes
- Legacy migration comments still mention older columns like `grade` or removed integrations, but the current runtime model and routers do not include eBay functionality


`POST /collection/release-assignments` is a separate owner-scoped action. Send `item_ids` plus the exact `assignments` snapshot from the collection 409 response (`assignment_id`, `list_id`, `item_id`, `quantity`). A changed snapshot returns 409 without mutation. The release is atomic, preserves collection ownership and product links, and reduces Real Deck plans only by the released copies. The collection 409 response lists all affected cards, binder/deck assignments and active product sources.


### Bulk-removal API workflow

Every inventory-changing action in this workflow is callable independently of the UI. Use the installation's normal authentication (for example an `Authorization: Bearer <token>` header). IDs below are database entry IDs, not TCGdex card IDs.

- `POST /api/collection/bulk-delete`: remove whole owned entries, with `{ "item_ids": [123, 124] }`.
- `POST /api/binders/{binder_id}/entries/bulk-delete`: remove entries from that binder only, with the same payload shape and binder-entry IDs.
- `POST /api/decks/{deck_id}/entries/bulk-delete`: remove entries from that deck only, with the same payload shape and deck-entry IDs.
- `POST /api/collection/release-assignments`: release explicitly confirmed binder/real-deck assignments without deleting ownership. Send the selected `item_ids` and the exact `assignments` snapshot returned by a collection-removal 409. Each snapshot row contains `assignment_id`, `list_id`, `item_id`, and `quantity`. Changed assignments return 409 without mutation.
- `DELETE /api/products/{product_id}/cards/{product_card_id}`: unlink one product source without deleting the product or collection inventory and without recording a sale. Sale/trade history prevents unlinking.

For product unlinking from a displayed confirmation, pass **both** `expected_collection_item_id` and `expected_active_quantity` as query parameters. They are optional for backward compatibility, but pairing them protects against unlinking a link that changed after it was displayed. A mismatched entry/quantity returns 409; an incomplete pair or invalid value returns 422; missing/foreign links return 404. A successful response is the updated product, not a collection deletion.

Example product unlink (substitute the IDs and quantity from the 409 response's `conflicts[].products[]`):

```sh
curl --fail-with-body --request DELETE \
  --header "Authorization: Bearer $TOKEN" \
  "$BASE_URL/api/products/7/cards/42?expected_collection_item_id=123&expected_active_quantity=2"
```

Example explicit assignment release:

```sh
curl --fail-with-body --request POST \
  --header "Authorization: Bearer $TOKEN" \
  --header 'Content-Type: application/json' \
  --data '{"item_ids":[123],"assignments":[{"assignment_id":91,"list_id":8,"item_id":123,"quantity":2}]}' \
  "$BASE_URL/api/collection/release-assignments"
```

Neither action automatically retries collection deletion. After resolving every blocker, make a separate `POST /api/collection/bulk-delete` request. Each request is atomic; the complete multi-step workflow is not one transaction. The endpoints and optional unlink preconditions are also described by the backend's OpenAPI schema.


### Atomic failures and follow-up requests

Bulk collection/list removal, assignment release and product unlinking remain all-or-nothing **per request**. Business-rule failures return a structured `detail` object with:

- `code` and `message`: machine-readable category and readable explanation.
- `changed: false`: the failed request committed no inventory changes.
- `blockers`: all blockers found for that request, rather than only the first blocked entry. Each includes a reason `code`, `resource`, relevant submitted IDs and an `action` such as `release_assignments`, `unlink_products`, `refresh_confirmation`, `remove_from_request`, or `cannot_unlink_history`.
- `conflicts`: collection card names/printing details, assigned lists and exact copy counts, and product sources. Existing collection-conflict fields remain compatible.
- `resolutions`, where applicable: proposed API `method`, `path` and exact snapshot `body` for explicitly confirmed follow-up calls. These are suggestions, never actions automatically executed by the server. Product resolutions mark `can_execute: false` and list `blocked_by_history` when sale/trade provenance prevents unlinking.

A mixed request containing unavailable IDs and owned blocked entries reports both categories. Missing, wrong-list and foreign-owned IDs use the same `not_found_or_not_accessible` reason and disclose only IDs already supplied by the caller, not another owner's card names, product names or list contents. Such requests return 404; relationship/stale-confirmation conflicts return 409. Invalid request bodies still use standard 422 validation errors. Authentication/authorization failures and unexpected server errors are not card-by-card business-rule results.

A client can inspect a collection failure, explicitly approve and submit the returned assignment-release and product-unlink resolution bodies, then separately retry the original collection deletion. Removing invalid IDs changes the requested batch and must be an explicit client decision, not an automatic best-effort retry. Each follow-up has its own transaction and may itself reject a stale snapshot.

### Bulk product unlink

`POST /api/products/cards/bulk-unlink` accepts 1–5000 unique product-link snapshots:

```json
{
  "links": [
    {"product_id": 7, "product_card_id": 42, "collection_item_id": 123, "active_quantity": 2},
    {"product_id": 8, "product_card_id": 43, "collection_item_id": 124, "active_quantity": 1}
  ]
}
```

Every field is a strict positive integer; `active_quantity` is at most 999. Duplicate `product_card_id` values are rejected. A success returns `unlinked_ids`, `unlinked_links` and `unlinked_copies`. Purchases, owned quantities, private photos and catalogue cards are preserved, and no sale/trade entry is created.

If **any** link is unavailable, changed or protected by sale/trade history, **no links** are removed. The structured failure reports every discovered `not_found_or_not_accessible`, `product_link_changed` and `product_history_protected` blocker. `current_links` includes owner-safe current snapshots and names so clients can refresh their confirmation; multiple reasons can apply to the same link. Missing/foreign links are not included in `current_links`.

The popup exposes this API as **Unlink listed products**, with a separate confirmation for the full displayed link/copy totals. Individual unlink remains available and backward compatible. Collections remain limited to 500 entries and assignment release to 5000 assignments per request. If a resolution exceeds these documented bounds, explicitly choose a smaller request; do not assume multiple requests form one atomic transaction.
