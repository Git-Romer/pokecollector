# Frontend Reference

React 18 SPA built with Vite. Source lives under `frontend/src/`.

## Browser Support

The frontend uses Tailwind CSS v4, which requires Safari 16.4+, Chrome 111+, or Firefox 128+. Older browser versions are not supported by this frontend build.

## Installable web app

The app can be added to an iPhone Home Screen (Share, then Add to Home Screen) and runs in its own window. Installability needs no flag. Offline start needs the opt-in service worker described below.

- `public/manifest.json` declares `id`, `scope`, `start_url: /`, `display: standalone`, `theme_color`/`background_color` `#08080f` and four icons (`any` and `maskable`, 192 and 512 px).
- Icons live in `public/icons/` with a version suffix in the filename (`pc-*-v3.png`). nginx serves `.png` as `immutable` for a year, so a changed icon needs a new filename, not a query string. The older root icons stay for `og:image` and proxy allow-lists.
- `index.html` links the 180 px opaque `apple-touch-icon` and sets the iOS meta tags (`apple-mobile-web-app-capable`, `mobile-web-app-capable`, `apple-mobile-web-app-title`, `apple-mobile-web-app-status-bar-style=black`).
- `AppNav.jsx` pads the top strip and positions the floating Home button with `env(safe-area-inset-*)`, so they clear the notch and home indicator.
- Standalone detection (`offline/capabilities.js`): `navigator.standalone === true || matchMedia('(display-mode: standalone)').matches`.
- nginx revalidates `/`, `/index.html`, `/manifest.json` and SPA deep links (`Cache-Control: no-cache`); the security headers live in `nginx-security-headers.conf`, which `nginx.conf` includes in every location that sets its own `add_header`.
- `scripts/pwa-assets.test.mjs` and `scripts/nginx-config.test.mjs` guard these files and run as part of `npm test`.

## Service worker (opt-in)

The service worker is off by default. `PWA_ENABLED=true` on the frontend container turns it on; user-facing behaviour is in [`PWA.md`](PWA.md), the design in `PWA_OFFLINE_DESIGN.md` §6.3.

- `src/sw/sw.js` is the worker: a classic script with no imports and two build-time placeholders (`__BUILD_ID__`, `/*__PRECACHE__*/`) that are valid JavaScript unreplaced. `src/sw/sw.kill.js` is the kill worker.
- `npm run build` runs `vite build` and then `scripts/build-sw.mjs`, which writes `dist/sw.real.js` and a byte-identical `dist/sw.js`, copies `dist/sw.kill.js`, prints the precache size and fails above 12 MiB. `index.html`, `robots*.txt` and `sw*.js` are never precached; the HTML shell is fetched at install and kept only if every `/assets/*` it references is in the manifest.
- At container start `docker-entrypoint.d/45-configure-pwa.sh` (after `40-configure-public-mode.sh`, which resets `index.html`) copies `sw.real.js` or `sw.kill.js` over `sw.js` and inserts `<meta name="pokecollector-pwa" content="sw=1;queue=0">`. `src/pwa/flags.js` reads it; without the tag the build-time `VITE_PWA_DEFAULT=on|off` applies (default off).
- `src/pwa/register.js` registers the worker (production, secure context, flag on), checks for updates when the app returns to the foreground, handles `?pc_sw=off` and exposes `addUpdateGuard(fn)` so features can block an update while work is in flight. `components/pwa/UpdateBanner.jsx` shows the update bar.
- `src/utils/memoryBlob.js` copies upload files into memory when a PWA flag is on (WebKit empty-body bug); `api/client.js` uses it for its six multipart uploads.
- Tests: `src/sw/sw.test.js` (worker loaded in a `node:vm` context), `scripts/build-sw.test.mjs`, `scripts/configure-pwa.test.mjs` run in `npm test`. `npm run test:pwa` builds with `VITE_PWA_DEFAULT=on`, serves `dist/` on port 4175 and drives real Chromium (`tests/pwa/`; install the browser with `npx playwright install chromium`).
- Shell scripts must keep LF line endings (`.gitattributes`); a CRLF entrypoint fails inside the container.

## Route Table

Routes are defined in `frontend/src/App.jsx`.

| Route | Component File | Notes |
|------|----------------|-------|
| `/login` | `pages/Login.jsx` | Multi-user login screen |
| `/auth/oidc/complete` | `pages/OidcComplete.jsx` | Public, one-use handoff completion route; does not read provider code/state from the URL |
| `/` | `pages/HomeScreen.jsx` | Portal-style home screen |
| `/dashboard` | `pages/Dashboard.jsx` | Portfolio summary |
| `/search` | `pages/CardSearch.jsx` | Card search, scanner entry, and multi-select bulk add |
| `/scans` | `pages/ScanQueue.jsx` | Persistent scan inbox |
| `/scans/:jobId` | `pages/ScanQueue.jsx` | Review one queued scan job |
| `/offline` | `pages/OfflineCenter.jsx` | Home-only Sync center: admin server synchronization; connection, waiting items, storage, capabilities and reset when `OFFLINE_QUEUE_ENABLED` is on |
| `/collection` | `pages/Collection.jsx` | User collection |
| `/collection/user/:userId` | `pages/UserCollection.jsx` | Read-only view of another user's collection |
| `/pokedex` | `pages/Pokedex.jsx` | Grouped or exact-form National Pokédex completion overview |
| `/pokedex/:dexId` | `pages/PokedexSpecies.jsx` | Species/form detail, related forms, and exact matching card printings |
| `/sets` | `pages/Sets.jsx` | Set browser |
| `/sets/:setId` | `pages/SetDetail.jsx` | Set checklist |
| `/artist/:artistName` | `pages/ArtistChecklist.jsx` | Every card by an artist with owned/missing progress |
| `/artists` | `pages/Artists.jsx` | Artist directory with collection progress |
| `/wishlist` | `pages/Wishlist.jsx` | Wishlist and alerts |
| `/binders` | `pages/Binders.jsx` | Unified Binders, Planned Binders, Planned Decks, and Real Decks |
| `/binders/:binderId` | `pages/BinderDetail.jsx` | Binder or Planned Binder detail |
| `/decks` | redirect | Redirects Card List discovery to `/binders` |
| `/decks/inventory` | redirect | Legacy redirect to `/binders` |
| `/decks/compare` | `pages/DeckCompare.jsx` | Side-by-side Deck comparison |
| `/decks/:deckId` | `pages/DeckEditor.jsx` | Planned or Real Deck editor |
| `/decks/:deckId/build` | redirect | Legacy Deck Builder redirect |
| `/analytics` | `pages/Analytics.jsx` | Analytics tabs |
| `/products` | `pages/Products.jsx` | Sealed products; `?productId=<id>` opens that product's cards panel |
| `/trades` | `pages/Trades.jsx` | Trade journal and valuation |
| `/leaderboard` | `pages/Leaderboard.jsx` | Multi-user leaderboard |
| `/leaderboard/compare/:userId` | `pages/Compare.jsx` | Trainer comparison |
| `/achievements` | `pages/Achievements.jsx` | Current user achievements |
| `/achievements/:userId` | `pages/Achievements.jsx` | Another user's achievements |
| `/settings` | `pages/Settings.jsx` | App settings and admin tools |
| `/migration` | `pages/CardMigration.jsx` | Custom card migration queue |
| `/u` | `pages/PublicDirectory.jsx` | Anonymous public trainer directory |
| `/u/:handle` | `pages/PublicProfile.jsx` | Anonymous public trainer profile |
| `/u/:handle/decks` | `pages/PublicProfile.jsx` | Anonymous shared Deck directory for one trainer |
| `/u/:handle/binder/:binderId` | `pages/PublicBinderView.jsx` | Anonymous shared collection Binder |
| `/u/:handle/wishlist` | `pages/PublicWishlistView.jsx` | Anonymous searchable, filterable public Wishlist |
| `/u/:handle/deck/:deckId` | `pages/PublicDeckView.jsx` | Anonymous read-only Deck cards, validation, analytics, and probabilities |
| `/__card-system` | `pages/CardSystemGallery.jsx` | Development-only shared component gallery |

Price amounts throughout the app use the selected currency. Cardmarket values and
purchase prices are stored in EUR; TCGPlayer values are stored in USD. The backend
synchronizes EUR- and USD-based exchange-rate sets and currency metadata into a
shared per-installation database cache, which supports offline conversion with the
last saved rates. Wishlist thresholds are entered and displayed in the selected
currency, then converted to EUR for storage and comparison. Exports and Telegram
use the same cached conversion; when no rate has ever been synced, they show the
selected currency as unavailable rather than displaying an EUR/USD amount. The
Supporters panel is the only exception: historical donation totals stay in their
recorded currencies so they are not presented as exact converted gift amounts.

## Auth Flow

### `AuthContext`

Defined in `frontend/src/contexts/AuthContext.jsx`.

Responsibilities:

- Fetches `/api/auth/mode` on startup
- In single-user mode, attempts `/api/auth/me` without a token
- In multi-user mode, restores user from stored token if present
- Exposes:
  - `user`
  - `loading`
  - `status` (`loading`, `ready`, `offline` or `degraded`)
  - `offline` (`degraded` or `offline`)
  - `multiUser`
  - `authMode`, `passwordLoginEnabled`, `oidcEnabled`, and `oidcDisplayName`
  - `loginUser(token, userData)`
  - `updateCurrentUser(updates)`
  - `logout()` (async; asks the offline logout guard first)
  - `setLogoutGuard(fn)`

With the offline queue flag on, a failed startup with a valid cached sign-in (`pc.auth.snapshot`, see `docs/PWA.md`) sets `status` to `degraded`: the cached user is shown, the retry timer keeps running and a success returns to `ready`. `OfflineProvider` (`src/offline/`) owns the outbox and registers the logout guard.

Security-related behavior:

- `logout()` removes token and user from local storage
- Logout forces a full page reload to clear cached React Query data and prevent cross-user leakage
- Axios also clears auth state on `401`
- OIDC completion, identity, link and unlink requests opt out of the generic `401` session-clearing interceptor so a failed account-link operation does not silently log the user out

### Login, OIDC Completion, and Password Change

- `pages/Login.jsx` is only used when `multiUser === true`
- The login form follows `/api/auth/mode` capabilities: local/mixed modes can show password login; an enabled provider adds a configured-label sign-in action; OIDC-only mode does not show a password form
- `pages/OidcComplete.jsx` initially posts an empty JSON body with browser-bound cookies. A login result is passed to `loginUser`; a link result preserves the current session and returns to Settings. For a new identity without a usable provider name, `{username_required: true}` opens an account-name form without creating a session. Submitting `{username}` retries completion; only the allowlisted invalid/taken-name errors keep the form editable. The original 60-second handoff expiry still applies. Provider callback values and tokens are not read from the frontend URL.
- OIDC error query values map through a fixed, prototype-safe translation allowlist; provider error text is never rendered directly
- `App.jsx` defines an inline `ForcePasswordChangeScreen`
- If `user.must_change_password` is true, normal app routes are blocked until `/api/auth/me/force-password` succeeds

## Settings & Localization

### `SettingsContext`

Defined in `frontend/src/contexts/SettingsContext.jsx`.

Provides:

- `settings`
- `updateSettings(updates)`
- `t(path)`
- `language`
- `priceDisplay`
- `pricePrimary`
- `pricePrimaryField`
- `currency`
- `currencySymbol`
- `exchangeRate`
- `formatPrice(eurAmount)`
- `formatUsdPrice(usdAmount)`

Notes:

- Translation data lives in `frontend/src/i18n/locales/*.json`; small `.js` import wrappers preserve existing loaders in `SettingsContext`.
- English is the source and runtime fallback. Missing target keys are allowed; blank values are not. Regional aliases continue to reuse their current base catalogue.
- `npm run check:translations` validates JSON, duplicate keys, value shapes, placeholders and literal UI keys. See [Translating PokéCollector](TRANSLATING.md) for contributor instructions and the pending Hosted Weblate setup.
- UI languages include all supported TCGdex language codes, plus Swedish. Regional variants such as `es-mx`, `pt-br`, `pt-pt`, `zh-tw`, and `zh-cn` are selectable from a compact dropdown in Settings.
- Legacy stored `zh` settings are normalized in the frontend to `zh-cn` for display
- EUR and USD source prices use the backend Frankfurter rate cache, which serves the latest saved quotes when the provider is offline

### `useTheme`

Defined in `frontend/src/hooks/useTheme.js`.

- Stores the selected theme in `localStorage`
- Applies theme via `data-theme` on `document.documentElement`
- Available themes:
  - `default`
  - `fire`
  - `water`
  - `grass`
  - `electric`
  - `psychic`
  - `dragon`
  - `dark`
  - `fairy`

## Navigation

### Home / Portal Navigation

- `pages/HomeScreen.jsx` is the main portal view
- The app now uses a compact navigation pattern with 6 primary portal items on the home screen
- Secondary sections are organized with grouped tabs on individual pages

### `TabNav`

Defined in `frontend/src/components/TabNav.jsx`.

- Reusable horizontal tab bar
- Marks a tab active if the current pathname equals or starts with the tab path
- Used by pages such as `Dashboard`, `Collection`, `Wishlist`, `Binders`, `Analytics`, `Products`, `Leaderboard`, and `Achievements`

### `Layout` and `AppNav`

- `components/Layout.jsx` wraps protected routes
- `components/AppNav.jsx` shows the current page title and multi-user logout control

## Key Screens

### `pages/Login.jsx`

- Multi-user login screen
- Supports quick return to the last signed-in user via `lastUser` and `lastUserAvatar` in local storage

### `pages/Leaderboard.jsx`

- Social ranking view for multi-user mode
- Uses `TabNav`

### `pages/Compare.jsx`

- Side-by-side trainer comparison
- Route parameter: `userId`

### `pages/Achievements.jsx`

- Shows achievements for current user or another user when `:userId` is present

### `pages/Settings.jsx`

- Mixes per-user preferences and admin-only controls
- Admin users can enable multi-user mode from Settings
- When multi-user mode is enabled, admin users see a **Users** tab
- The **Users** tab supports creating users, editing usernames/roles/passwords, activating/deactivating users, deleting other users, and forcing first-login password changes
- Includes:
  - profile name editing
  - avatar picker
  - OIDC identity status, mixed-mode link/unlink actions, and explicit local-password/confirmation prompts
  - theme picker
  - app language, primary/display price source, currency, and portfolio-basis controls
  - owner-photo preference and delete-all owner-photo action
  - cross-language price/image fallback preferences and digital-set visibility
  - public-profile, public-handle, and optional public-value controls
  - TCGdex sync-language selection for admins
  - Telegram configuration and guided Gemini/OpenAI-compatible scanner setup
  - administrator-only tested custom scanner models and server setup summary
  - per-user scanner diagnostics consent and explicit stored-data deletion
  - optional WhatTrack key for UK prices, which `card-system/WhatTrackPrices.jsx` shows below the other prices of an opened card
  - sync controls
  - auth mode toggle
  - backup and restore
  - Community sections for contributors and supporters

The supporter section calls the installation's own
`/api/community/supporters` endpoint once whenever the Community view is
entered. It retains the last valid result only in the browser's in-memory query
cache, hides that cache while the entry fetch is pending or after it fails, and
performs no timed, background, or focus-based refreshes. Above the supporter
cards it shows the supporter count, combined donation count, and exact
known-currency totals grouped by currency; mixed-currency records are identified
instead of being combined into a misleading amount. The browser never calls the
public website registry directly, and no supporter projection is persisted by
the installation.

### Collection and Card Lists

Collection has three layouts: the existing grid and list, and **By Pokémon**.
The species layout groups the already filtered and sorted collection, with names
from the existing Pokédex catalogue (`GET /api/pokedex/species`). Group headers
show distinct localized printings, copy totals and the same canonical value used
by the collection summary. Cards depicting several species appear once under
the first valid species. Trainer, Energy, custom and unclassified cards remain
available under **Other cards**. This organises owned cards; the Pokédex remains
the separate discovery and completion view.

Analytics retains the contributor's species-duplicates feature as an alternate
view inside the existing **Duplicates** tab, not another top-level tab. The
existing **By card** view stays the default; the **By Pokémon** icon uses the
same Pikachu silhouette as Collection. Species data is requested only when that
view is selected, and the chosen view and folds survive switching Analytics tabs. Species show distinct printings, combined copies and
values, with every group initially open and independently foldable.
Each printing opens the shared card dialog, including owner-supplied photos.
Large printing lists use the same shared windowing component with measured rows;
collection edits and photo changes invalidate the species summary. Multi-species
Collection cards retain the contributor's extra-species badge.

Every Collection species panel starts expanded and can be folded independently. Closed
panels do not mount card controllers. Open panels pass their complete arrays to
the shared `WindowedCardGrid` with `deferOffscreen`: an IntersectionObserver
keeps distant grids as full-height placeholders without multiplying the card
controller or scroll-observer budget. Inactive virtualizers retain their measured
footprint; compact Analytics rows supply a conservative initial row estimate.
Focused cards remain mounted. Do not replace this with mapped
grids or truncate the data. The icon-only layout button retains a localized
accessible name and tooltip. Its bundled Pikachu silhouette is derived from
[PokeAPI dream-world artwork](https://github.com/PokeAPI/sprites/blob/master/sprites/pokemon/other/dream-world/25.svg),
with all fills made monochrome. Pokémon artwork remains the property of
Nintendo, Creatures, GAME FREAK and The Pokémon Company; this is not an
assertion of an independent open-source artwork license.
The existing collection tile renderer, edit dialog and full filtered selection
scope are reused, including the 500-entry selection limit. Closing a panel does
not discard selection. Group order is National Dex order; the selected collection
sort applies within each group. No separate species analytics screen is added.
API clients can obtain the same grouping through `GET /api/collection/by-species`.


`pages/Collection.jsx` owns filtering, strict CSV import, export actions,
printing-detail tags, and private owner-card photos. Owner photos are loaded
through authenticated endpoints and can be preferred over catalogue artwork in
the current user's UI.

The collection editor and card-detail Owned copies tab display the API's reason
when an edit or removal is rejected. Active product links must be unlinked from
the product's cards panel before removing the collection row; links with sale
history remain protected. Copies allocated to Card Lists must be released first.
A rejected action keeps the dialog and collection entry available.

`components/ProductSourceList.jsx` is shared by both Owned-copy dialogs. It shows
each active link's product name, type, purchase date, and quantity, with a direct
link to `/products?productId=<id>`. `pages/Products.jsx` resolves that ID against
the signed-in user's product list and opens the existing cards panel; closing
the panel removes the query parameter.

Product-link conflicts return a structured API detail with a stable `code`, a
human-readable `message`, and owner-scoped `product_sources`. The shared
`components/ActionErrorNotice.jsx` keeps that message in the open dialog and
reuses `ProductSourceList` for navigation. Other failures continue through the
shared API error formatter.

`pages/Binders.jsx`, `pages/BinderDetail.jsx`, `pages/DeckEditor.jsx`, and
`pages/DeckCompare.jsx` share the Card List domain. Physical Binders and Real
Decks allocate exact owned copies from one capacity pool. Planned Binders and
Planned Decks store requirements without reserving inventory. The Deck editor
adds validation, composition, shortage, legality, probability, duplicate, and
planned/real conversion tools. See [`CARD_LISTS.md`](CARD_LISTS.md).

### Bulk removal within one view

Collection, binder details and the deck editor each have their own **Select**
control. Select individual entries, or use **Select visible** for the current
filter, then **Remove selected**. Confirmation shows both entry and copy counts.
Up to 500 entries can be selected per request. Cancellation keeps the selection;
leaving selection mode clears it. Changing a filter drops hidden selections.

Collection removal deletes all copies in each selected collection entry, not
other entries for the same catalogue card. Existing binder/deck allocations and
active product links still block the entire selection. Release allocations in
the appropriate list first. Binder and deck removal changes only that list,
releasing its applicable allocations without reducing collection quantities.
Planned lists change only their plan. There is no combined remove-everywhere action.

The shared `useBulkRemoval` hook and `BulkRemovalToolbar` coordinate confirmation,
selection and cache refresh; the existing card gallery displays selected entries.
Failures keep the selection visible. A pending operation cannot be submitted twice.

### Search, Pokédex, products, and trades

`pages/CardSearch.jsx` keeps free text and advanced filters in the URL. Filters
cover number, set, category, type, subtype, rarity, HP range, artist, rule text,
language, sort, and pagination. Text matching is accent-insensitive; card-code
queries such as `PFL 001` or `30C 001` use the same route. The Pokédex detail screen applies
the compatible `dex_id` filter in Grouped mode and `pokedex_entry_id` in
Separate forms mode when it loads matching printings.

`pages/Pokedex.jsx` derives owned/missing species or form entries from collection data and
supports search, generation/region, and status filters. It uses German species
metadata when the app language is German and English metadata otherwise.
`pages/PokedexSpecies.jsx` reuses the card grid for grouped or exact-form printings and related-form navigation.

`pages/Products.jsx` covers sealed/opened product lifecycle, batch entry,
images and Cardmarket links, linked pulls, sales/flat gains, and realized versus
unrealized results. `pages/Trades.jsx` previews values and records editable
incoming/outgoing card and cash changes while keeping the collection in sync.

### Public profile routes

The `/u` route tree is intentionally outside `ProtectedRoutes`. It consumes
only `/api/public/*` serializers, not authenticated collection responses. The
admin master switch and trainer opt-in gate the public profile. Collection
Binders and Decks require individual opt-ins, while the Wishlist uses a
profile-wide Private, Trade matches, or Public choice. The separate
value-visibility preference controls whether prices are returned.

`PublicProfileShell` and `TabNav` provide one Binders/Wishlist/Decks profile
layout. Public card grids use `CardListGallery` in catalogue-only public mode;
public Decks reuse `DeckCompositionBar`, `DeckValidationPanel`, and
`DeckAnalyticsPanel`. The public mode never invokes owner-photo or authenticated
collection-card presentation, and Deck comparison is omitted because it depends
on private user-owned lists. Reverse-proxy installations must also allow the narrow route set in
[`REVERSE_PROXY_AUTH.md`](REVERSE_PROXY_AUTH.md).

## Card UI

### Card grid performance

New features and updates that render card grids must reuse
`components/WindowedCardGrid.jsx`, alongside the shared card renderer. This also
applies to artist gallery tiles and each set group in the artist checklist.
Pagination and lazy artwork are useful, but do not replace windowing: a window
mounts only nearby rows while reserving space for the complete result.

Pass the complete filtered page as `items`, a stable identity through `getKey`
when an item has no card `id`, and the existing renderer as `renderItem`. Keep
totals, grouping, sorting, API pagination and bulk selection based on the full
data, never the currently mounted DOM. The 500-entry selection limit still
applies. Do not change API responses to fit the visible window.

The component detects the page or nearest constrained vertical scroller,
preserves keyboard focus and fixed-card controllers during responsive reflow,
and retains the existing CardImage viewport gate and Holo behaviour. Preserve
these contracts rather than building a page-specific virtualizer. Use
`measureRows` for composite tiles whose metadata is outside the standard card
caption. `overscanItems` defaults to 40 extra items on either side; the artist
gallery uses 12 tiles because each can contain three artworks. A genuinely
small, fixed-size display can remain static, with its bound explained in the PR.

For every new consumer, test desktop and mobile layouts, a large result with
bounded mounted items, reaching the final item, scrolling back, resizing while
scrolled, keyboard focus, dialogs and actions, and complete totals/selection.
Check grouped and ungrouped layouts, image remounts and enabled Holo effects
where applicable. Include Chromium and WebKit/Safari checks for layout or
loading changes, and distinguish automated fixtures from real-backend checks.

### Shared card system

Feature pages import the public API from `frontend/src/components/card-system`. Its high-level components are `CardDisplay`, `CardRow`, `CardIdentity`, `CardDialog`, `CardLegend`, and `CardStack`.

The system centralizes card structure, borders, image handling, badges, ownership and unavailable states, responsive behavior, and keyboard/touch interactions. Pages supply data, layout, and actions rather than assembling their own card visuals.

Approved `CardDisplay` variants include `grid`, `carousel`, `ranking`, `selectable`, `artwork`, and `compact-artwork`. A development-only component gallery is available at `/__card-system`.

`CardImage` keeps its viewport gate and preserves native `loading="lazy"` after
an image enters that gate. Explicit `loading="eager"` still takes priority. The
shared WebKit viewport fallback, image retry state and cached-view remount
handling remain in place. Public artwork can be served by the bounded proxy
cache described in [BACKEND.md](BACKEND.md#image-caching); private owner photos
are excluded.

A catalogue frame showing the large proxy paints that printing's small scan
underneath while the large one loads, then cross-fades the large scan in over
240 ms (no transition under `prefers-reduced-motion`). The underlay is
decorative, non-interactive, never the zoom source, and only appears when the
card records a small scan; owner photos, custom cards, custom-image proxies and
cards without a small scan keep the previous skeleton.

See [`CARD_SYSTEM.md`](CARD_SYSTEM.md) for usage, design tokens, review guidance, and the contributor-friendly process for proposing a new shared variant.

`CardItem.jsx`, `UnifiedCard.jsx`, and the low-level state components remain implementation details of this public system and should not be imported by feature pages.

The shared catalogue card dialog's Add to collection quantity can remain blank
while editing. Submission stays disabled until it is an integer from 1 to 999,
matching `/api/collection/`; the request still sends a numeric quantity. Home and
Dashboard show `top_cards[].display_price` for each most-valuable card, keeping
quantity badges and quantity-based portfolio totals separate.

`ImageZoomOverlay.jsx` provides the shared click/touch artwork inspection used
outside scanner comparison. It supports zoom, pan, keyboard close, and preserves
the normal Card Display click contract. Printing-detail badges and the unified
primary-price presentation are supplied through the same shared card state so
feature pages do not invent competing labels.

The optional Holo effect client reads the published-design list from `/api/holo/list`, then resolves the exact card/language/finish/profile through `/api/holo/current` and its immutable `/api/holo/versions/:version/manifest` and `/assets/:role` routes. Released images default to the public publisher at `https://pokecollector.romerg.de`; rendering remains opt-in through Advanced Holo, while an enabled offline collection download also preloads available effects for the owned Holo and Reverse Holo printings. The shipped Nginx `connect-src` permits that exact HTTPS origin, not arbitrary websites. For source builds, the frontend Dockerfile accepts `VITE_HOLO_EFFECTS_API_BASE_URL` as a build argument; the local Compose build override forwards the same variable. An explicitly empty value selects same-origin `/api/holo/` routing for a trusted development proxy, while an unset value keeps the official publisher. Setting a container runtime environment variable does not rewrite an already-built Vite bundle. A custom publisher requires a rebuilt frontend and a matching explicit `connect-src` entry in its Nginx configuration; it must also allow the requesting app origin in its public-read CORS configuration. FastAPI does not proxy publisher routes. Keep the dashboard website/OAuth origin unchanged and add the collection app's exact origin to `HOLO_EFFECTS_ALLOWED_ORIGINS` for public effect reads only. Functional previews require trusted HTTPS: ordinary LAN HTTP does not provide the Web Crypto SHA-256 verification used here, and missing verification fails closed. List/current metadata and official-image fingerprints have a five-minute durable cache with offline fallback; versioned manifests and PNG assets are immutable and validated before use, including a fresh hash check of saved PNG bytes. A reachable publisher returning no matching design is not treated as an offline outage. Effects apply only when the official large-image fingerprint, card ID, and language exactly match the published record, and only to the user's opted-in `Holo` or `Reverse Holo` variant with a matching `holo` or `reverse` finish. Effect availability never adds a collection finish or gates inventory writes. The existing treatment remains in place when a matching verified effect is unavailable; profiles describe rendering, not another physical finish. The preference defaults off. The client never reads contributor evidence or direct storage URLs.

### Offline Holo effects

`offline/holoCache.js` keeps verified public effect dependencies separately from private, user-scoped collection metadata. Ordinary browsing uses `pc-holo-browse-v1`, capped at 160 MiB and 1,024 entries. Enabled collection downloads use `offline/collectionHoloDownload.js` to pin the matching design list, official-image fingerprint, current pointer, version manifest, masks and foil maps in `pc-holo-collection-v1`, outside browsing eviction. The PWA precaches the shared renderer textures with its application shell. Duplicate printings are downloaded once; custom cards, Normal printings and cards without a matching published design are not assigned an effect.

The existing authenticated `/api/collection/offline-manifest` supplies collection rows and the existing public Holo API supplies effect metadata/assets. This remains a browser-local download operation, not a new server-side job. A collection download is not complete until required effect bytes have passed integrity checks and durable storage. Cancellation, account changes, storage denial and insufficient space must not produce a successful download status. Disabling collection downloads removes both Holo caches with downloaded artwork and preserves unsent scans. Browser storage can still be removed by the user or evicted by the browser; offline availability requires a completed download, an installed/cached shell and browser storage support.

The Holo query uses `networkMode: 'offlineFirst'`, so a fresh application document can resolve its saved effect while offline. The targeted `playwright.holo-geometry.config.js` suite covers both native geometry/coverage and a cold-document offline restart with the real service worker, CacheStorage, verified image decoding and zero further effect API requests.

### `pages/CardSearch.jsx`

- Main search UI for locally cached TCGdex cards and matched custom cards
- Uses the shared `SelectionToggle` and `SelectionActions`: **Select cards** replaces the title-row actions with the selection count and bulk controls. The header has no selection-only padding, background or blur; the same horizontal entrance as set selection runs once on entry and respects reduced motion.
- Restores scanner/custom-card actions on **Cancel selection**. On mobile, the shared action bar stays above navigation with reserved bottom space for the last result.
- Can select the current page or all matching search results. The all-matching control uses a compact icon/count with a full tooltip and accessible label below the widest desktop breakpoint, keeping the title row stable in English and German.
- Preserves Clear and shared printing-detail selection.
- Bulk-add sends selected cards to `/api/collection/bulk-add` with default quantity `1`, condition `NM`, the default available variant, no purchase price, the card language and selected printing-detail tags
- Bulk-add success toast reports added, updated, and failed counts

### `pages/SetDetail.jsx`: adding several cards

Choose **Select cards** beside the set title, then select individual cards or use **Select filtered** to include every card matching the current ownership and rarity filters, including cards outside the mounted grid window. `SelectionActions` and `SelectionToggle` preserve the binder's selection-mode presentation: clicking Select replaces the usual title-row actions, enables card selection, and makes that title header sticky on desktop without adding padding, a background or backdrop blur; on mobile, the actions sit above navigation with reserved bottom space. The set page opts into a 200 ms horizontal entrance for the counter and first two controls: they start 20 px to the right, briefly pass their final position by 2 px, and settle. The final review action stays anchored. This explicitly reproduces the type of movement visible in the Safari binder recording rather than depending on incidental button-width transitions; other consumers do not opt in, and reduced-motion preferences disable it. Preserve flat action-child positions so React reuses the original buttons and their existing CSS transitions run; nesting the actions in a fragment or synthesizing new keys remounts them and loses that transition. Use the binder's primary-to-ghost action styling and full **Cancel selection** label to retain the responsive row change. Selection survives sorting and filter changes; **Cancel selection** clears it and restores the normal actions, and navigating to another set starts a fresh selection. The usual card dialogs and add-owned-to-binder action remain available outside selection mode. The review dialog shows each card's small proxied catalogue image beside its name, collector number, quantities and condition, using the shared `CardImage` loading/error handling.

**Review selected** opens the shared `BulkCollectionAddReview` dialog. Each card defaults to one copy of its normal/default available finish and Near Mint (`NM`) condition. Enter quantities from 0 to 999 for each available finish, with 0 excluding that finish. For example, enter Normal `2` and Reverse Holo `1` to add both printings of one card. Known Holo-only cards default to Holo, not Normal; if catalogue availability is unknown, the same canonical finish options as the individual card dialog are offered. Condition is chosen per card and applies to its selected finishes. Purchase price is unset and printing-detail tags are empty; use the individual dialog for those details.

This uses the existing authenticated `POST /api/collection/bulk-add` endpoint, so scripts and other clients can perform the same operation without the frontend:

```json
{"items":[{"card_id":"<exact checklist card ID>","quantity":2,"condition":"NM","variant":"Normal","purchase_price":null,"lang":"en","printing_details":[]}]}
```

Use the exact IDs and language from `GET /api/sets/{set_id}/checklist`. Multiple finishes are separate entries with the same card ID. The endpoint returns `added`, `updated`, `failed`, and `errors`; quantities increment matching existing collection rows. Its existing per-item commits are unchanged: a failed item does not roll back successful items. The review dialog shows returned failures and never resubmits that batch. A lost response is reported as an uncertain outcome, not a confirmed failure; check the collection before starting another add. Rapid confirmation clicks are synchronously locked, and closing or editing is disabled during submission. This is an online operation, not a new offline queue.

### Scanner and review inbox

`components/UnifiedCardScanner.jsx` is the capture-only entry point. It supports the native device camera and gallery uploads, a live webcam mode, stages one or more photos, allows per-photo individual recognition overrides, and includes an optional positioning guide beside **Take photos**. Every submission enqueues a persistent job and routes to the same review inbox, including a one-photo scan.

The scanner exposes **Take photos** and **Choose from gallery**. **Take photos** opens a small choice: **Single photo** retains the existing native-camera file input (where the device/browser supports it); **Continuous capture** opens the in-app camera preview. Neither opening this choice nor using Single photo starts a live camera stream. Continuous capture includes the explanation: ‘Keep the camera open and take photos automatically when each card is held steady.’ Cancel returns to staging without discarding photos. If live camera access is unavailable, only Continuous capture is disabled; Single photo and gallery selection remain available.

`components/WebcamCapture.jsx` provides that continuous preview. Choose **Continuous capture**, allow camera access, and hold a card inside the guide. A small grayscale sample of the visible guide checks movement and image detail over a roughly 700 ms hold. Normal capture is more tolerant of handheld jitter: brief wobbles can preserve the hold, but sustained or large movement resets it, and the current frame must be quiet before capturing. Capture uses Normal tolerance and requests the default rear-facing camera automatically, without camera or tolerance selectors. The browser decides which rear lens to provide. The preview height follows the available viewport so the camera and Capture/Done controls fit together; the guide remains larger on tall phones. Motion sensors are not required or enabled for capture. Start scanning stays hidden while capturing, including at the 50-photo limit: press Done first to stop the camera and review the staged batch. This is a capture heuristic, not card detection, and a patterned background or glare can affect it. **Capture** provides a manual fallback. Space/Enter also capture when focus is outside interactive controls; normal button and editable-field keyboard behaviour is preserved.

Each photo retains the full camera frame and joins the local staging batch, up to 50 photos. **Done** stops the camera and returns to the photo grid without discarding the batch. The live preview is not continuously uploaded. **Start scanning** uploads the staged photos through the existing recognition/review queue; a capture does not directly add a card to the collection. Closing, clearing or submitting stops the camera, as does leaving the view. Photos still being encoded after exit or a camera change are discarded. Capture requests do not overlap. Camera interruption and playback failure offer a retry rather than leaving a false live state.

The automatic trigger waits for a scene change after a capture before it can fire again, but this is not identity-based duplicate detection. Prefer manual capture when lighting or movement prevents a reliable automatic capture. Browser permission and a secure context (HTTPS or localhost) are required. An unavailable API or insecure context disables **Continuous capture**; native photo/gallery capture stays available.

With the offline queue enabled, submissions use `offline/ops/scanSubmit.js` to save the batch before upload, wait at most five seconds for immediate delivery and otherwise show the saved-on-device state. Staged photos and in-progress submissions block service-worker updates. With the queue disabled, the existing online upload path is retained.

The staging screen also offers an optional **File cards into** destination (`components/ScanDestinationField.jsx`): a Binder or Real Deck, the only Card List types that hold exact owned copies. Planned binders and decks are not offered — they are targets, not places a card can go. The choice is validated when the job is enqueued and travels with the job, including through the offline outbox, so a scan queued on the device still files into the same list when it is uploaded later. Filing itself happens inside the atomic add-and-resolve transaction, on the copies that request adds: it is capped by the item's unallocated quantity and the per-card 1–99 range, and a shortfall never rolls back the collection add. The review page then explains a partial or skipped filing in a second toast. One limitation follows from that: if the chosen list is deleted (or stops being a Binder/Real Deck) while a scan is still queued, the queued upload is rejected as an unknown card list rather than silently filing into the collection only; the item stays in the Sync center with its photos and can be discarded there.

`pages/ScanQueue.jsx` and `components/ScanReview.jsx` show job progress, retry countdowns/reasons, sanitized source photos, ranked candidates, failed items, individual retry, dismissal, and collection-add review. The navigation badge counts outstanding items. A confirmed candidate id is sent when resolving an item so opted-in diagnostics can be labelled with human-reviewed ground truth.

Opening a candidate starts a full-screen linked pan/zoom comparison (`CardZoomModal`, `useLinkedZoom` in `components/ScanReview.jsx`): scroll or click to zoom toward the pointer (up to 6x), drag to pan, arrow keys step through the other candidates for that photo while the zoom/pan position is preserved, and Escape backs out of the zoom before closing the modal. Candidate images load progressively (`useCandidateFullImage`): a blurred thumbnail stand-in shows instantly and crossfades to the full-resolution image once decoded, sourced from the backend's candidate-image cache with a CDN fallback. Thumbnails are prefetched as soon as a photo's candidates arrive; the high-resolution image prefetches on hover/touch (`usePrefetchMatchImages`, `prefetchImage`). Accepting a match from the zoom view opens the same add-to-collection modal used elsewhere; a second, quieter **Add as NM · <finish>** action files the shown candidate immediately as one Near Mint copy without the form. It waits for the selected-language catalogue data and uses the same default finish as the add form: Normal when available, otherwise the first supported finish. That quick add is explicit rather than an automatic accept: it sends the form's defaults (quantity 1, no printing details, no purchase price, the match's language) and still retains and attaches the scan photo best-effort. Both paths atomically add and resolve the scan before automatically opening the next unresolved photo in the job (`openNextReview` in `ScanQueue.jsx`), so a failed request stays on the current review and a batch can be cleared without returning to the list between cards. A candidate whose printed set total contradicts the recognized photo shows a ⚠ badge in the grid. Once an item is resolved it collapses to a compact green-check row (recognized name and number), re-expandable as a read-only review on click, so a long batch stays scannable without allowing the same scan to be added twice.

Rate-limit countdowns distinguish daily quota from ordinary throttling. Queued
photos remain available only while their item needs review and are deleted on
confirmation/dismissal; jobs expire after 14 days. Before an atomic
add-and-resolve request, the frontend retains the source Blob in memory. When
the confirmed card has no catalogue or custom fallback artwork, it then makes a
best-effort upload into the user's private collection-card photo storage.
Failure to retain that optional copy never rolls back the collection add.

The AI/Card Scanner section in `pages/Settings.jsx` shows **Share scanner diagnostics** as an available control only when the server configured writable `SCAN_TRACE_DIR` storage. The toggle is off by default. Turning it off stops future tracing without deleting existing data; the adjacent confirmed delete button removes all stored diagnostics for the current user and remains available through the stable cleanup path when new collection is disabled.

## API Layer

`frontend/src/api/client.js` is the central Axios client.

Notable frontend API bindings include:

- auth mode and force-password endpoints
- GitHub community endpoints
- social endpoints for leaderboard / compare / achievements
- selective backup download via `downloadBackup(include)`
- Card List/Deck allocation and conversion endpoints
- product lifecycle, linked-card ledger, and trade endpoints
- Pokédex, profile, and anonymous public-profile endpoints
- authenticated collection-card photo and printing-detail-tag endpoints

## Offline outbox

`frontend/src/offline/` holds the client side of the offline queue designed in `docs/PWA_OFFLINE_DESIGN.md` (§6.2). The library is wired in by `OfflineProvider` (P5) and the sync center (P6). The scanner queues scan photos through `ops/scanSubmit.js`. Items are kept in IndexedDB and replayed from the page (Safari has no Background Sync); the server's `Idempotency-Key` contract makes a repeated send harmless.

### Module map

| Module | Role |
|--------|------|
| `constants.js` | Every tunable of design §6.2.1, plus `uploadTimeoutMs(bytes)` and `attemptTimeoutMs(item)` |
| `uuid.js` | `uuidv4()` from `crypto.getRandomValues` (never `randomUUID`) |
| `debug.js` | `applyDebugParams()`, `debugFlag(name)` — see flags below |
| `capabilities.js` | `getCapabilities()` by feature detection only |
| `outbox/db.js` | `openOutboxDb()`, ordered `migrations`, `versionchange` handling |
| `outbox/store.js` | `createStore(db)`: enqueue, claim, outcomes, retry/edit/discard, history, meta — single transactions, compare-and-set |
| `outbox/states.js` | State transition table as data, `canTransition()` |
| `outbox/classify.js` | Table-driven HTTP outcome classification (`classifyResponse`) |
| `outbox/probe.js` | `/api/health` reachability probe and banner tracking |
| `outbox/backoff.js` | Full-jitter backoff and `parseRetryAfter` |
| `outbox/lease.js` | Single-flight lease row in `meta` |
| `outbox/events.js` | `BroadcastChannel` change notifications with a `storage`-event fallback |
| `outbox/replay.js` | The replay session (probe → claim → fetch → classify → apply), circuit breaker, 429 pause |
| `outbox/ops/*.js` | `scanUpload`, `collectionAdd`, `wishlistAdd`: request builders, response validators, post-sync cache invalidation |
| `outbox/index.js` | `createOutbox({ctx, flags, fetchImpl, now, rng, queryClient, …})` |
| `durability.js` | `requestPersistence()`, `readEstimate()`, canary (`initCanary`/`checkCanary`), `ageWarning()` (design D12) |
| `routes.js` | `OFFLINE_ROUTES` and `isOfflineRoute(pathname)`: pages that stay usable while the server is unreachable |
| `useOffline.js` | `useOffline()`: two failed probes or `navigator.onLine === false` |
| `syncToasts.js` | Coalesced "synced" / "failed" toasts and the last-synced time |
| `readCache.js` | Read cache (P8): `persist`, `restore`, `purge`, `purgeOthers`, `purgeAll` over the `pokecollector-readcache` database (allow-listed TanStack queries per origin and user id; 10 MiB per collection query, 5 MiB per other query, 20 MiB total, 30 days, `appVersion` match) |
| `OfflineProvider.jsx` | Owns the outbox, the logout guard (`runLogoutGuard`, which also purges the read cache), storage protection, the eviction notice and the read cache wiring: `purgeOthers` on user change, `restore` before protected routes mount on a degraded start (1.5 s cap), `persist` while signed in |

### Sync center components (P6)

The red Sync button on Home opens `/offline` directly. There is no floating global sync button, intermediate sheet, or Settings entry. Server synchronization remains available there to admins even with offline features disabled; offline controls require `OFFLINE_QUEUE_ENABLED`.

| Component | Role |
|-----------|------|
| `components/sync/StaleDataLabel.jsx` | "Showing saved data from …" in `Layout` while a restored copy is shown and the server is not reachable; also exports `SavedAtContext`/`useSavedAt` |
| `components/sync/SyncSheet.jsx` | Shared `SyncControls`, `SyncItemList`, and `StorageSummary` rendered by `/offline`; no modal wrapper |
| `components/sync/OfflineBanner.jsx` | Banner at the top of `Layout` while offline |
| `components/sync/EvictedNotice.jsx` | Blocking notice when the browser removed the offline database |
| `components/OfflineUnavailable.jsx` | Replaces pages that need the server while offline (anything outside `OFFLINE_ROUTES`) |
| `components/pwa/InstallHint.jsx` | iOS "Add to Home Screen" card (Home and `/offline`) |

### Item states

States: `pending`, `sending`, `retry_wait`, `blocked` (`lastError.code` is `auth`, `proxy`, `wrong_account`, `server_old` or `newer_schema`), `failed`. Terminal: `sent` (item deleted, history row written) and `cancelled` (item and photos deleted).

| Trigger | Result |
|---------|--------|
| Enqueue committed | `pending` |
| Claim (compare-and-set) | `sending` with an expiring claim |
| Valid 2xx JSON | `sent` (also for `Idempotent-Replayed: true`) |
| Network error, timeout, 500, 502/503/504, 409 `idempotency_in_progress` | `retry_wait` (`maybeApplied` when the request may have reached the server) |
| 429 | back to `pending`; the whole engine pauses (`Retry-After` or 60 s, doubling, max 900 s) |
| 401 JSON, HTML/redirect/non-JSON 400-404, 409 `wrong_account`, old server | `blocked` |
| Other definitive 4xx, malformed 2xx, 12 server errors | `failed` |
| Claim expired (app killed) | `retry_wait`, `maybeApplied` |
| User Retry / Edit / Discard | `pending` (Retry keeps the key; Edit of a never-sent add rotates it) / `cancelled` |

### Constants

`PACE_MS` 2000, `PROBE_TIMEOUT_MS` 5000, `PROBE_BACKOFF_MS` 15/30/60/120 s, `JSON_TIMEOUT_MS` 20 s, upload timeout `clamp(30 s + bytes/40 KiB/s, 60 s, 290 s)`, backoff 5 s base / 15 min cap with full jitter, `MAX_SERVER_ERRORS_PER_ITEM` 12, lease 30 s TTL with 10 s heartbeat, `STALE_UNKNOWN_OUTCOME_MS` 12 days, history 100 rows / 14 days, outbox caps 500 items / 300 MiB / 100 MiB kept free, item caps 12 photos / 10 MiB (a single photo may be up to 15 MiB). The authoritative values are in `constants.js`.

### Debug flags

Production builds honour three harmless `localStorage` flags, set by opening `/?pc_debug=<names>` (comma-separated, fixed allow-list; the parameter is stripped afterwards). `/?pc_debug=off` clears all three.

| Name | Effect |
|------|--------|
| `forceUnreachable` | The reachability probe fails without touching the network |
| `forceQuota` | `enqueue` rejects with `{code: 'quota'}` |
| `forceLostResponse` | A replay response is discarded and treated as a network error (tests the lost-response path) |

## Removed / No Longer Documented

- No eBay integration in the current frontend
- No grading UI in the current frontend


Bulk selection starts from **Select cards** in each view header. Selection actions remain sticky on desktop without adding header padding, a background band or backdrop blur, and stay above navigation on mobile. A blocked collection-removal popup names every affected card and its lists/products. Assignment removal requires its own confirmation; collection deletion requires a separate retry and confirmation. Product sources are shown but never automatically unlinked.


The conflict popup also offers a separately confirmed **Unlink from product** action beside each product source. It calls the documented product DELETE endpoint with the displayed collection-entry ID and active quantity as preconditions. Failed/history-protected links remain visible; unlinking never deletes ownership or records a sale. Collection removal still needs a separate retry and confirmation.


**Unlink listed products** submits every displayed product-link snapshot in one atomic bulk API call, rather than looping individual requests. A failed bulk call keeps every displayed blocker and does not report a partial success. A separate collection-removal retry is still required. API business failures provide structured blocker codes and follow-up resolution payloads; unavailable entries are not silently dropped from a requested deletion.
