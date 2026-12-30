# ⚠️ Disclaimer
Everything below (and in this repo) is unapologetically vibecoded.
Expect vibes, not guarantees. Proceed with good humor and version control.

Contributions are welcome. Open a pull request for fixes, features, or docs. Not sure where to start? Open an issue and we'll chat. Small improvements are great.

For translations, use [Weblate](https://pokecollector.romerg.de/translations/projects/pokecollector/frontend/) in your browser or submit a GitHub PR. The [translation guide](docs/TRANSLATING.md) explains how to contribute, when saved edits reach GitHub, and how translator credit is retained.

Found a bug or have an idea? Open an issue. Include steps to reproduce, expected vs. actual behavior. Screenshots or logs help.

Fork, branch, and submit a focused PR. Add or update tests and docs as needed. Explain the "why" and link related issues. Make sure checks pass.

Be kind. Be clear. Assume good intent. Keep feedback constructive.

# 🃏 PokéCollector

> A self-hosted, full-stack Pokémon TCG collection manager for cards, sealed products, binders, analytics, scanning, and multi-user collections.

- 🌐 **Website:** [pokecollector.romerg.de](https://pokecollector.romerg.de/)
- 👤 **Creator:** [Gilles Romer](https://romerg.de/)
- ✉️ **Contact:** [info@romerg.de](mailto:info@romerg.de)

![Version](https://img.shields.io/badge/version-v1.68.0-e3000b?style=flat-square) ![Dark Theme](https://img.shields.io/badge/theme-dark-1a1a2e?style=flat-square) ![TCGdex](https://img.shields.io/badge/card%20data-TCGdex-e3000b?style=flat-square) ![Docker](https://img.shields.io/badge/deploy-Docker-2496ed?style=flat-square) ![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688?style=flat-square) ![React](https://img.shields.io/badge/frontend-React%2018-61dafb?style=flat-square) [![Support animal rescue](https://img.shields.io/badge/support-animal%20rescue-e3000b?style=flat-square)](https://pokecollector.romerg.de/#support)

**Current version:** `v1.68.0` · Releases are tracked on the [GitHub Releases page](https://github.com/Git-Romer/pokecollector/releases).

![WebApp Preview](preview-homescreen.png)

---

## 📑 Table of Contents

- [Features](#-features)
- [Quick Start](#-quick-start)
- [Reverse Proxy Authentication](#-reverse-proxy-authentication)
- [Managing Users](#-managing-users)
- [OpenID Connect Authentication](#-open-id-connect-authentication)
- [Environment Variables](#-environment-variables)
- [Sync Behavior](#-sync-behavior)
- [Architecture](#-architecture)
- [Tech Stack](#-tech-stack)
- [External Sources](#-external-sources)
- [Documentation](#-documentation)
- [Configuration Reference](#-configuration-reference)
- [Updating](#-updating)
- [Community Projects](#-community-projects)
- [Support](#-support)
- [License](#-license)

---

## ✨ Features

### 📦 Collection Management
- Installable on iPhone and Android: add it to the Home Screen for a full-screen app with its own icon (optional offline start and offline scan queue with `PWA_ENABLED=true` / `OFFLINE_QUEUE_ENABLED=true`, see [`docs/PWA.md`](docs/PWA.md))
- Add cards with quantity, condition, variant, and purchase price
- Variants are now limited to `Normal`, `Holo`, `Reverse Holo`, and `First Edition`
- Add reusable, owner-scoped printing-detail tags such as signed, stamped, misprint, or altered; tags follow the physical copy through products and trades
- Keep one private owner photo per owned card identity; use it as an artwork fallback by default or prefer it everywhere
- Card rarity is read-only from TCGdex and displayed separately from variant
- Track localized TCGdex card rows separately by language code, including all supported TCGdex languages
- Manually create owner-scoped custom cards not present in TCGdex
- Share manual cards as copy-only templates so other trainers receive independent cards and portfolio values

### 🔍 Search & Scanning
- Search the locally cached card database by name, number, set, category, type, subtype, rarity, HP range, artist, and attack/ability/rule text
- Short-code search like `PFL 001`
- Accent-insensitive, URL-backed filters make advanced searches bookmarkable and preserve them across navigation
- Multi-select search results and bulk-add matching cards to the collection
- Unified persistent scanner with individual and composite batch recognition, via Gemini, Anthropic Claude, or any OpenAI-compatible vision endpoint
- Persistent, restart-safe scan queue with a review inbox, 14-day expiry, and automatic retries that do not consume recognition attempts for rate limits
- Shared provider quota handling honors reset metadata and prevents queued scans from repeatedly hitting a blocked key or local endpoint; Gemini keeps its existing daily-quota classification and pacing
- Deterministic matching ranks local number, printed total, set code, regulation mark, artist, and HP before optional visual verification
- Conservative local pHash matching can resolve exceptionally clear candidates without a second Gemini request and safely abstains on ambiguous photos
- Native camera and gallery capture with an optional positioning guide; queued photos are sanitized and deleted after confirmation or dismissal
- When a confirmed card has no catalogue or custom fallback artwork, its sanitized scan is retained as that user's private card photo on a best-effort basis
- Scanner strips suffixes like `ex` / `GX` / `VSTAR` for broader matching
- Optional consent-controlled scanner diagnostics for installations that enable `SCAN_TRACE_DIR`; disabled per user by default with a separate delete action
- Card modal auto-preselects a likely variant from TCGdex variant flags

### 🗂️ Sets, Card Lists & Wishlist
- Set overview with completion progress and per-set checklist
- National Pokédex #001–1025 with compatible grouped completion plus separately tracked Mega, Alolan, Galarian, Hisuian, and Paldean forms
- Unified Card Lists for physical Binders, Planned Binders, and playable Decks
- Exact owned-copy allocation across physical Binders and Real Decks, with shared capacity limits and total/unique counts
- Planned Binders track future collection projects without allocating owned copies
- Persistent Deck Builder for 20-, 40-, and 60-card lists, with editable targets, ownership totals, shortage warnings, validation, analytics, and probabilities
- Explicit actions send missing Planned Binder or Deck copies to the global Wishlist
- Convert between Planned and physical Binders, import/export Binder CSV files, and populate a physical Binder from an owned set
- Wishlist with Telegram (and optional web push) price alerts and profile-wide Private, Trade matches, or Public visibility

### 📈 Prices, Portfolio & Analytics
- Cardmarket EUR pricing and TCGPlayer USD pricing via TCGdex
- Price history charts and portfolio snapshots
- Optional UK prices in pounds from WhatTrack on opened cards, off until a user adds a personal API key
- Dashboard, duplicates, top movers, rarity stats, and investment tracker
- Sealed product tracking with batch creation, lifecycle states, product images/Cardmarket links, linked pulls, a realized-gains ledger, and realized/unrealized P&L
- Trade journal with incoming/outgoing cards and cash, automatic collection updates, editable trades, valuation, and trade analytics

### 👤 Single-User & Multi-User
- Single-user mode: no login required, auto-auth as admin
- Multi-user mode: JWT login, admin/trainer roles, separate user data
- Optional native OIDC sign-in for multi-user installations, with mixed local-password mode or OIDC-only mode
- Per-user settings for language, currency, Telegram keys, scanner provider keys, and a WhatTrack key
- Force password change support on first login
- Profile avatar and profile name editing
- Optional public trainer directory, profiles, shared Binders, Wishlists, Decks, and value visibility, all opt-in and admin-gated
- Cascade deletion of user-owned data

### 🃏 Deck Builder

Decks are user-owned Card Lists with a target size of **20**, **40**, or **60** cards (60 is the default). They are private by default and may be shared individually through an enabled public profile. A **Planned Deck** may contain owned or unowned catalogue cards, shows shortages against the available collection, and can add missing copies to the global Wishlist. Required quantities may exceed current ownership, so the list can be completed before every physical card has been acquired.

A **Real Deck** represents cards that have actually been set aside. It accepts only free copies from the collection and reserves those exact copies automatically, using the same shared allocation limits as a physical Binder. A Planned Deck can become a Real Deck once every required copy is available; converting it back releases all reserved copies without changing the planned card quantities.

Binders, Planned Binders, Planned Decks, and Real Decks share the existing `binders` and `binder_cards` tables and common Card List components. Planned rows store the localized `Card.id` printing identity, while Real Deck allocations link to exact collection rows. The compatibility API remains available at `/api/decks` with CRUD routes and nested `/entries` operations.

### 🏆 Social & Community
- Leaderboard, trainer comparison, and achievements in multi-user mode
- View other trainers' collections from the Leaderboard
- Optional public trainer profiles with trainer-name URLs, a public directory, individually shared collection Binders and Decks, configurable Wishlist visibility, and opt-in market values
- Public Wishlists expose catalogue details and requested quantities only; public Decks reuse the read-only Deck composition, validation, analytics, and probability views without exposing ownership or allocation data
- Admin-controlled public sharing switch, disabled by default on new and upgraded installations
- Community section in Settings with GitHub contributors and PokéCollector supporters

### 🎨 UX & Localization
- Compact portal navigation with 6 primary home items and grouped tab navigation
- App UI translations for all supported TCGdex languages, plus Swedish
- 9 Pokemon-type color themes: Default, Fire, Water, Grass, Electric, Psychic, Dragon, Dark, Fairy

### ⚙️ Utilities
- CSV and PDF export
- Strict CSV collection import with a downloadable template; required row values are `set_code` and `number`, while `quantity`, `condition`, `variant`, `lang`, `purchase_price`, and `printing_details` may be blank
- Admin-only sync endpoints and scheduler controls
- Full SQL backup and atomic restore, plus selective backup groups for targeted exports
- Backend image proxy/cache for cards and sets

For complete recovery, use a **full** backup. Selective groups are intended for
targeted exports, may depend on rows outside their group, and do not currently
cover every newer feature table, such as trades and private collection-card
photos.

### CSV Collection Import

The Collection page includes an **Import CSV** action and a downloadable template. CSV imports are intentionally strict. The preferred header is exactly:

```csv
set_code,number,quantity,condition,variant,lang,purchase_price,printing_details
```

All columns must be present, but only `set_code` and `number` need values in each row. The legacy seven-column header without `printing_details` is still accepted and imports rows without printing-detail tags. Use the card code shown in PokéCollector/card lists, for example `ASC 152`: `ASC` goes into `set_code`, and `152` goes into `number`.

| Column | Required value? | Notes |
| --- | --- | --- |
| `set_code` | Yes | First part of the card code shown in the app, e.g. `ASC` from `ASC 152`. |
| `number` | Yes | Second part of the card code shown in the app, e.g. `152` from `ASC 152`. |
| `quantity` | No | Defaults to `1`; must be `1`-`999` when provided. |
| `condition` | No | Defaults to `NM`; allowed: `Mint`, `NM`, `LP`, `MP`, `HP`. |
| `variant` | No | Leave blank or use `Normal`, `Holo`, `Reverse Holo`, `First Edition`. |
| `lang` | No | Defaults to `en`; accepts any supported TCGdex language code. |
| `purchase_price` | No | Optional per-card purchase price. |
| `printing_details` | No | Reusable tags separated by `\|`, for example `Pokémon stamp\|Cracked ice`. Up to 10 unique tags are allowed per row; each tag may contain up to 80 characters and cannot itself contain `\|`. |

Example:

```csv
set_code,number,quantity,condition,variant,lang,purchase_price,printing_details
ASC,152,2,NM,,en,,Pokémon stamp|Cracked ice
PFL,001,1,LP,Reverse Holo,de,1.25,
```

If any row contains a wrong value or an unknown card code, the import does not add any cards. The response shows the affected row number, so the CSV can be corrected and uploaded again.

---

## 🚀 Quick Start

### Prerequisites
- [Docker](https://docs.docker.com/get-docker/)
- [Docker Compose](https://docs.docker.com/compose/)

### 1. Download & Configure

```bash
mkdir pokecollector
cd pokecollector
curl -fsSL -o docker-compose.yml.new https://github.com/Git-Romer/pokecollector/releases/latest/download/docker-compose.yml
mv docker-compose.yml.new docker-compose.yml
curl -fsSL -o .env.new https://github.com/Git-Romer/pokecollector/releases/latest/download/pokecollector.env.example
mv .env.new .env
```

Edit `.env` and set a secure `POSTGRES_PASSWORD`. You may also set
`JWT_SECRET_KEY` yourself; leaving it empty generates and persists a strong key
under `data/auth/`:

```env
POSTGRES_PASSWORD=your_secure_password
JWT_SECRET_KEY=some_long_random_string

# Optional
ADMIN_USERNAME=admin
ADMIN_PASSWORD=your_admin_password
GEMINI_API_KEY=your_gemini_key
GEMINI_MODEL=gemini-flash-latest
TELEGRAM_BOT_TOKEN=your_bot_token
TELEGRAM_CHAT_ID=your_chat_id
TCGDEX_SYNC_LANGUAGES=en,de
PUBLIC_MODE=false
CORS_ORIGINS=https://yourdomain.com
# Host ports, if 8000 or 3000 are already taken on this host
BACKEND_PORT=8000
FRONTEND_PORT=3000
```

The release Compose file pulls the published `amd64` or `arm64` frontend and
backend images from GitHub Container Registry automatically. Source code is not
required for a normal installation. Contributors who want to build locally can
clone the repository and use the build override documented in
[`CONTRIBUTING.md`](CONTRIBUTING.md).

### 2. Start

```bash
mkdir -p data/pokedex-images backups
docker compose up -d
```

### 3. Open

| Service | Default URL | Host port variable |
|---------|-------------|--------------------|
| App | http://localhost:3000 | `FRONTEND_PORT` |
| API docs | http://localhost:8000/docs | `BACKEND_PORT` |

### 4. First Sync

On first launch, trigger a sync from the app to populate sets and cards from TCGdex.

After upgrading an existing catalogue, the backend automatically runs the one-time Pokédex metadata backfill in the background and records completion in the database. If you need to retry or inspect it manually, run:

```bash
docker compose exec backend python -m scripts.backfill_pokedex_metadata --limit 5000
```

Repeat the metadata command until `attempted` is `0`. You can optionally pre-cache all species images:

```bash
docker compose exec backend python -m scripts.cache_pokedex_images
```

See [National Pokédex documentation](docs/POKEDEX.md) for the data model, routes, cache behavior, and Cardmarket links.

See [Card Lists and Decks](docs/CARD_LISTS.md) for Binder, Planned Binder,
Planned Deck, and Real Deck behavior, including shared owned-copy allocation.

See [Deployment and releases](docs/DEPLOYMENT.md) for image names, supported
platforms, version pinning, updates, rollback, and the automated release flow.

For scanner keys, hosted OpenAI, Anthropic Claude, Ollama, and other compatible vision servers, see the [scanner provider setup guide](docs/scanner-providers.md).

### 5. Login

- In single-user mode, login is skipped and the app auto-authenticates as admin
- In multi-user mode, use the admin account created from `ADMIN_USERNAME` / `ADMIN_PASSWORD`
- If `ADMIN_PASSWORD` is omitted, a random password is generated and written to `data/auth/initial_admin_password` (mode `0600`). The first-run log names that file and never prints the password; read it with `docker compose exec backend cat data/auth/initial_admin_password`, keep it safe, then delete it. The first multi-user sign-in requires choosing a new password.
- In single-user mode the app signs in as the bootstrap admin directly, so any forced password change waits until multi-user mode is enabled and a password login happens.

> [!WARNING]
> Single-user mode has no authentication: every client that can reach the app is treated as the administrator. Use it only on a trusted local network. Do not expose a single-user installation to the internet; enable multi-user mode and protect public deployments with HTTPS and an appropriately configured reverse proxy.

---

## 🔐 Reverse Proxy Authentication

If PokéCollector is protected by Authentik, Authelia, oauth2-proxy, or another forward-auth layer, the proxy checks requests before they reach PokéCollector. Enabling public profiles inside the app is therefore not enough on its own. The proxy must also allow the public pages, their public API calls, and the assets those pages use.

See [Reverse proxy authentication](docs/REVERSE_PROXY_AUTH.md) for the complete route list, Authentik examples, and a verification checklist. Do not bypass authentication for all `/api` routes. This forward-auth configuration is separate from native OIDC login described below.

---

## 👥 Managing Users

User management is available from the app UI when multi-user mode is enabled.

1. Log in as an admin user.
2. Go to **Settings**.
3. Enable **Multi-User Mode** if it is not enabled yet.
4. Open the **Users** tab in Settings.

From the **Users** tab, admins can:

- add new users
- edit existing users
- change user roles between `admin` and `trainer`
- activate or deactivate users
- delete other users
- force new users to change their password on first login

The **Users** tab is only visible to admin users and only while multi-user mode is enabled. In single-user mode, PokéCollector skips login and uses the bootstrap admin account automatically.

### Enabling multi-user mode without locking yourself out

Turning on multi-user mode enforces the login screen immediately and signs you out, and you then sign back in as the bootstrap admin. In single-user mode you never had to enter that password, so if you did not set `ADMIN_PASSWORD` it is the generated one in `data/auth/initial_admin_password` (the first-run log names the file); the first multi-user sign-in then requires choosing a new password. If that file is no longer available, reset the password **before** enabling multi-user mode. From the host:

```bash
# Docker
docker compose exec backend python -m scripts.set_admin_password
# Native install (run in the backend virtualenv, from the backend working directory)
python -m scripts.set_admin_password
```

The script prompts for the new password (add `--username <name>` for a non-default admin, or `--make-admin` if the only admin was demoted).

### Recovering from a lockout

If you are already locked out of legacy multi-user mode while `AUTH_MODE=local`, set `USER_MODE=single` in the environment and restart. That pins single-user mode and disables the login screen regardless of the stored setting, so you regain local admin access; reset the password with the script above, then remove the variable and restart to return to multi-user mode. While `USER_MODE` is set, the Multi-User Mode toggle in Settings is disabled and shows that the environment controls it. Because `USER_MODE=single` disables the login screen, treat it as a local/LAN recovery tool and do not leave it set on an internet-facing install. (`USER_MODE=multi` pins multi-user mode instead, which is safe to leave set.)

`USER_MODE=single` is not a recovery path when `AUTH_MODE=mixed` or
`AUTH_MODE=oidc-only`; those modes require authentication and reject the
conflicting setting. For OIDC account recovery, use the procedures in
[OpenID Connect Authentication](docs/OIDC_AUTHENTICATION.md).

---

## 🔑 OpenID Connect Authentication

Native OIDC is optional and configured with the backend's `AUTH_MODE` and
`OIDC_*` environment variables. Start in `mixed` mode to link an existing local
administrator before switching to `oidc-only`; OIDC-only startup requires an
active linked administrator and does not create an admin from provider claims.
In `mixed` mode, any identity the provider authenticates is provisioned a trainer
account on its first sign-in, so restrict access to this client at the provider.
See [OpenID Connect Authentication](docs/OIDC_AUTHENTICATION.md) for provider
registration, rollout, account linking/unlinking, recovery, and security details.

---

## 🔧 Environment Variables

### Required

| Variable | Description | Default |
|----------|-------------|---------|
| `POSTGRES_PASSWORD` | Required for bundled Compose. Empty or bundled-default credentials stop startup; existing databases need a matching role-password rotation. See [Database password](docs/DEPLOYMENT.md#database-password). | No usable default |

### Recommended

| Variable | Description | Default |
|----------|-------------|---------|
| `JWT_SECRET_KEY` | Secret that signs login tokens. Anyone who knows it can forge a session for any account, including admin, so treat it as sensitive. Leave it unset to have a strong key generated and persisted automatically (under `data/auth/`); set it only if you want to control the value or share it across replicas. An empty value is ignored rather than used. | Generated and persisted |

### Optional

| Variable | Description | Default |
|----------|-------------|---------|
| `ADMIN_USERNAME` | Username for the bootstrap admin account | `admin` |
| `ADMIN_PASSWORD` | Password for the bootstrap admin account | Random; written to `data/auth/initial_admin_password` (mode `0600`) |
| `GEMINI_API_KEY` | Initial Gemini key for the admin user; other users configure their own key in Settings | *(empty)* |
| `GEMINI_MODEL` | Gemini model used by the card scanner. Change this if Google retires the default model for new API keys. | `gemini-flash-latest` |
| `OPENAI_SCANNER_ENABLED` | Exposes the OpenAI-compatible provider in Scanner Settings. It stays hidden until deliberately enabled by an administrator. | `false` |
| `OPENAI_PROVIDER_LABEL` | Friendly name shown in Scanner Settings, for example `Local Ollama`. | `OpenAI` for the hosted API; `OpenAI-compatible` for a custom endpoint |
| `OPENAI_BASE_URL` | OpenAI-compatible endpoint for the card scanner. Point it at a local server such as Ollama, llama.cpp or LM Studio (for example `http://host.docker.internal:11434/v1` when the model runs on the Docker host, or `http://127.0.0.1:11434/v1` for a non-container install). Deliberately an administrator setting: a user-supplied backend URL would let any account direct the server at an arbitrary host. On Linux, the model service must listen on an address reachable from Docker (for example `0.0.0.0:11434`, restricted with the host firewall); listening only on `127.0.0.1` is not reachable through `host.docker.internal`. | `https://api.openai.com/v1` |
| `OPENAI_MODEL` | Installation-default OpenAI-compatible vision model. | `gpt-5.6-luna` |
| `OPENAI_ALLOWED_MODELS` | Comma-separated administrator allowlist shown as a guarded dropdown. The installation default is always included. | `OPENAI_MODEL` only |
| `OPENAI_API_KEY_REQUIRED` | Explicitly require or omit a per-user key. If unset, hosted OpenAI requires a key and custom endpoints do not. | *(automatic)* |
| `GEMINI_ALLOWED_MODELS` | Comma-separated administrator allowlist shown as a guarded dropdown. | `GEMINI_MODEL` only |
| `ANTHROPIC_SCANNER_ENABLED` | Exposes the Anthropic Claude provider (native Messages API) in Scanner Settings. It stays hidden until deliberately enabled by an administrator. Each user adds their own key. | `false` |
| `ANTHROPIC_MODEL` | Installation-default Claude model for the card scanner. | `claude-haiku-5-5` |
| `ANTHROPIC_ALLOWED_MODELS` | Comma-separated administrator allowlist shown as a guarded dropdown. The installation default is always included. | `ANTHROPIC_MODEL` only |
| `SCAN_TRACE_DIR` | Enables consent-controlled scanner diagnostics when set to a writable container path. With the standard compose volume, use `/app/data/scan-traces`. Each user must still opt in separately in Settings. | *(empty / disabled)* |
| `SCAN_TRACE_STORAGE_DIR` | Stable cleanup path for previously stored scanner diagnostics. Standard Docker Compose sets this to `/app/data/scan-traces`; custom deployments should keep it pointed at the storage location even when `SCAN_TRACE_DIR` is unset. | `/app/data/scan-traces` with Docker Compose |
| `TELEGRAM_BOT_TOKEN` | Fallback Telegram bot token for the admin user. Resolved from the environment at request time rather than copied into the database; Settings reports it as environment-provided. Existing stored values, including legacy values, remain overrides until explicitly cleared with **Use server configuration** in Settings. | *(empty)* |
| `TELEGRAM_CHAT_ID` | Fallback Telegram chat ID for the admin user. Resolved from the environment at request time rather than copied into the database. Existing stored values, including legacy values, remain overrides until explicitly cleared with **Use server configuration** in Settings. | *(empty)* |
| `TCGDEX_SYNC_LANGUAGES` | Initial admin default for TCGdex set/card sync languages on first launch only. After bootstrap, the DB setting in Settings is authoritative. Comma-separated TCGdex language codes, or `all` to enable every supported TCGdex language. Empty or invalid values safely fall back to `en,de`. Extra languages increase sync time, API calls, and database size. | `en,de` |
| `USER_MODE` | Pin the legacy local single-user or multi-user mode from the environment, overriding the stored setting and disabling the in-app toggle. `single` forces single-user (no login screen) and is a recovery hatch only when `AUTH_MODE=local`; it conflicts with OIDC-enabled modes. `multi` forces multi-user. Unset means the in-app setting controls the mode when `AUTH_MODE=local`. | *(unset)* |
| `AUTH_MODE` | Pin authentication policy: `local` preserves existing behavior, `mixed` enables local passwords plus OIDC, and `oidc-only` disables password login and requires an active linked administrator at startup. `mixed` and `oidc-only` conflict with `USER_MODE=single`; changing the value requires a backend restart. | `local` |
| `OIDC_ISSUER_URL` | Exact issuer identifier from the provider's discovery document. Required for `mixed` and `oidc-only`; OIDC discovery is derived from this value. | *(empty)* |
| `OIDC_CLIENT_ID` | Confidential OIDC client's client ID. Required for `mixed` and `oidc-only`. | *(empty)* |
| `OIDC_CLIENT_SECRET` | Confidential OIDC client's secret. Keep it private and out of Git. Required for `mixed` and `oidc-only`. | *(empty)* |
| `OIDC_REDIRECT_URI` | Exact registered callback URI, e.g. `https://cards.example.test/api/auth/oidc/callback`. Production requires HTTPS; the callback path is fixed. | *(empty)* |
| `OIDC_DISPLAY_NAME` | Friendly provider label shown in the login and account settings UI. | `Single sign-on` |
| `PUBLIC_MODE` | Enable SEO meta tags, Open Graph, and allow search engine indexing. Default blocks all crawlers. Recreate the frontend container after changing it. | `false` |
| `PWA_ENABLED` | Let the frontend save its own files on the device for offline start (needs HTTPS). Off by default. `false` is also the kill switch: it removes an installed service worker. Recreate the frontend container after changing it. See [docs/PWA.md](docs/PWA.md). | `false` |
| `VAPID_PRIVATE_KEY` / `VAPID_SUBJECT` | Optional web push (price alerts). Both are optional and are not passed through by the stock `docker-compose.yml`: the signing key is created in `./data/auth` on first use. See [docs/PWA.md](docs/PWA.md). | *(unset)* |
| `OFFLINE_QUEUE_ENABLED` | Offline scan queue, cached sign-in, sync center and iOS photo-upload hardening. Off by default; setting it back to `false` stops the queue and keeps waiting items on the device. | `false` |
| `POKECOLLECTOR_VERSION` | Optional frontend and backend image-tag override for controlled deployments and rollbacks. Leave unset to use the exact release bundled with `docker-compose.yml`; `latest` is available only when deliberately requested. | Bundled release version |
| `CORS_ORIGINS` | Comma-separated list of allowed origins for CORS. If empty or `*`, every origin is allowed but credentialed requests are not; set an explicit list to allow credentials from those origins. Set it to your domain for production (e.g. `https://pokecollector.romerg.de`). | *(all, without credentials)* |
| `PRE_UPGRADE_BACKUP_ENABLED` | Create an automatic SQL backup before startup migrations when an existing install starts on a new app version | `true` |
| `PRE_UPGRADE_BACKUP_REQUIRED` | Stop startup if the automatic pre-upgrade backup fails. Set to `false` only if you have another verified backup process. | `true` |
| `PRE_UPGRADE_BACKUP_KEEP` | Number of automatic pre-upgrade backups to retain in `/app/backups`; minimum `1` | `10` |
| `BACKEND_PORT` | Host port the backend is published on. Change it if another stack on the same host already uses `8000`. The container port is unaffected. | `8000` |
| `FRONTEND_PORT` | Host port the frontend is published on. Change it if another stack on the same host already uses `3000`. The container port is unaffected. | `3000` |
| `FORWARDED_ALLOW_IPS` | Comma-separated proxy addresses whose `X-Forwarded-For` header the backend trusts. Defaults to `POKECOLLECTOR_FRONTEND_IP`. To add a reverse proxy in front of the bundled nginx, list every proxy address including the frontend's; never use `*` while the backend port is reachable from outside the Compose network. | `POKECOLLECTOR_FRONTEND_IP` |
| `POKECOLLECTOR_FRONTEND_IP` | Fixed address for the bundled frontend container on the `app` network, outside its dynamic range. It is the proxy address the backend trusts. | `172.16.238.250` |
| `POKECOLLECTOR_NETWORK_SUBNET` | Subnet for the bundled `app` network. Change it, `POKECOLLECTOR_NETWORK_IP_RANGE` and `POKECOLLECTOR_FRONTEND_IP` together only if it is already used on the host. | `172.16.238.0/24` |
| `POKECOLLECTOR_NETWORK_IP_RANGE` | Dynamic address range inside that subnet for the other containers. The frontend address must lie outside it. | `172.16.238.0/25` |

This table covers variables passed through by the bundled Compose file. Custom
backend deployments can also set advanced process-level variables such as
`ADMIN_BOOTSTRAP_LOG` and the `POKEDEX_METADATA_BACKFILL_*` controls directly;
adding those names only to the project `.env` file does not configure the
standard Compose service.

Passwords are never logged, including when the generated-password file cannot
be written or already exists. The legacy `ADMIN_BOOTSTRAP_LOG` variable no longer
enables password logging. If the file cannot be created, the log explains how to
recover: run `docker compose exec backend python -m scripts.set_admin_password`
and enter the new password at its hidden prompts. Add `--username <name>` if you
changed `ADMIN_USERNAME`; do not pass the password as a command argument.
`AUTH_DIR` overrides the directory that receives the generated-password file
(default `data/auth/`, beside the JWT signing key; `DATA_DIR` and
`JWT_SECRET_FILE` move that default as well). The file is created once and is
never overwritten. Existing accounts and passwords are unchanged on upgrade.

The bundled exact version is the safe default. The separate frontend and
backend `latest` aliases cannot be updated as one atomic registry operation, so
using them deliberately may briefly mix releases if a promotion is interrupted.

The scanner provider variables are explained with copy-paste examples, user instructions, compatibility requirements, privacy notes, and troubleshooting in [docs/scanner-providers.md](docs/scanner-providers.md).
Administrators can also test an administrator-only custom model in Scanner Settings. A model that passes the multi-image capability check uses automatic visual verification. If it can inspect one image but cannot compare multiple images, an administrator may explicitly acknowledge and save a limited mode with visual verification disabled; the scanner displays a persistent warning while that mode is active.

Supported `TCGDEX_SYNC_LANGUAGES` codes: `en`, `fr`, `es`, `es-mx`, `it`, `pt`, `pt-br`, `pt-pt`, `de`, `nl`, `pl`, `ru`, `ja`, `ko`, `zh-tw`, `id`, `th`, `zh-cn`. The env value `all` expands to the full supported language list during first bootstrap.

### Optional scanner diagnostics

Scanner diagnostics require both server and user consent:

1. The administrator sets `SCAN_TRACE_DIR=/app/data/scan-traces` and restarts the backend.
2. A user enables **Settings → AI / Card Scanner → Share scanner diagnostics**. The toggle is off by default for every user.

Only that user's subsequent scan attempts are stored. Each trace contains the sanitized card photo, the generic prompt and raw text response from whichever provider ran the scan, parsed fields and token usage, TCGdex searches, ranked candidates, pHash/visual decisions, and errors. API keys and authentication credentials are never recorded.

Turning the toggle off stops future collection but deliberately retains existing diagnostics. There is no automatic expiry: files remain until the user presses the adjacent **Delete data** button or the account is deleted. Both actions remove only that user's stored trace JSON and photos. The stable `SCAN_TRACE_STORAGE_DIR` cleanup path keeps deletion available even while new collection is disabled. Files are created with private `0700` directory and `0600` file permissions and are not part of SQL backups.

To analyse consented traces inside the backend container:

```bash
docker compose exec backend python scripts/analyse_scan_traces.py /app/data/scan-traces --field-nulls --failures
```

English is used as the preferred fallback source for missing synced data, images, and prices when the same TCGdex card or set ID exists in English. Regional-only cards that do not exist in English are kept in their native language data instead of being guessed by name.

For Pokédex metadata only, full Pokémon card details can infer a missing TCGdex `dexId` from an exact English or German base species name. This covers cards like Mega Charizard / Mega-Glurak when TCGdex omits `dexId`, while avoiding non-Pokémon cards and unclear names.

The app UI language selector includes the supported TCGdex language set plus Swedish. The TCGdex sync-language selector controls card/set data sync only; changing the app UI language does not automatically sync additional card languages.

---

## 🔄 Sync Behavior

PokéCollector has separate sync paths so frequent price updates stay lightweight while catalogue updates remain controlled.

| Sync | Where it runs | What it updates | Limits and schedule |
|------|---------------|-----------------|---------------------|
| Small price sync | Home sync button and automatic price job | Prices for tracked cards in collections, wishlists, and binders | Runs every `30` minutes by default. Updates `max(1000, 75% of tracked unique cards)`, capped at `5000` cards per run. Missing-price cards are prioritized, but cards without public prices have a retry cooldown. |
| Forced price sync | Settings `Sync prices only` action | Prices for all tracked collection, wishlist, and binder cards | Runs on demand. It is not capped like the small automatic batch and bypasses the no-price retry cooldown. It does not sync sets, discover new cards, or refresh card images. |
| Full sync | Settings `Sync sets/cards` action and automatic full sync job | TCGdex set metadata, card lists, missing card details, tracked-card prices, pinned-set prices, custom-card matches, portfolio snapshots, and wishlist alerts | Runs every `5` days by default. The admin setting can change this to `1`, `2`, `3`, `5`, `7`, `14`, or `30` days. |

Full sync keeps heavier catalogue work bounded:

- incomplete sets and fallback-language sets have their card lists refreshed every full sync
- already-complete native sets are refreshed in a rotating batch of `25` sets per full sync, ordered by oldest set refresh time first
- missing full-card metadata enrichment is capped separately at `2000` cards per full sync
- normal price sync limits do not increase the full-card metadata cap

With the default `en,de` sync languages, the rotating complete-set refresh covers the current catalogue in roughly `70` days at the default `5` day full-sync interval. Manual full syncs also advance the rotation.

---

## 🏗️ Architecture

```text
pokecollector/
├── backend/         # FastAPI + SQLAlchemy + PostgreSQL
│   ├── api/         # Feature routers
│   ├── services/    # Auth, sync, scheduler, Telegram, TCGdex integration
│   ├── models.py    # ORM models
│   ├── schemas.py   # Pydantic schemas
│   └── database.py  # DB init and idempotent migrations
├── frontend/        # React 18 + Vite + Tailwind CSS
│   └── src/
│       ├── pages/
│       ├── components/
│       ├── contexts/
│       ├── hooks/
│       ├── i18n/
│       └── api/
└── docker-compose.yml
```

The old nested `pokemon-tcg-collection/` layout is no longer used.

---

## 🛠️ Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 18, Vite, Tailwind CSS, TanStack Query |
| Backend | Python 3.11, FastAPI, SQLAlchemy, APScheduler, Pydantic |
| Database | PostgreSQL 18 |
| Card Data | [TCGdex](https://tcgdex.dev/) |
| AI Scanner | Google Gemini (default), administrator-enabled Anthropic Claude, or an administrator-enabled OpenAI-compatible vision endpoint, including local Ollama, llama.cpp and LM Studio. Users only choose from approved providers and models; prompts and the scanner workflow stay provider-neutral. |
| Deploy | Docker + Docker Compose |

---

## 🌐 External Sources

PokéCollector is self-hosted, but it can call these external sources depending on enabled features and user actions:

| Source | Host(s) | Used for | When it is called |
|--------|---------|----------|-------------------|
| TCGdex | `api.tcgdex.net`, `assets.tcgdex.net` | Set/card catalogue data, images, prices, localized card metadata, Pokédex `dexId`, and Cardmarket product metadata | Initial sync, manual/admin sync, search fallbacks, metadata backfills, and card image display |
| PokeAPI sprites | `raw.githubusercontent.com/PokeAPI/sprites` | Profile/avatar GIFs, achievement badges, binder icons, National Pokédex sprites, and official artwork cache | Browser image display, Pokédex image cache misses, and `scripts.cache_pokedex_images` |
| Google Gemini | `generativelanguage.googleapis.com` | AI card scanner recognition | Only when scanner recognition is used and `GEMINI_API_KEY` is configured |
| OpenAI-compatible endpoint | `OPENAI_BASE_URL`, by default `api.openai.com` | AI card scanner recognition | Only after an administrator enables the provider and a user selects it. Card photos are sent to the configured endpoint, which may be a server on your own network. |
| Anthropic Claude | `api.anthropic.com` | AI card scanner recognition | Only after an administrator enables the provider and a user selects it and adds a key |
| WhatTrack | `api.whattrack.io` | UK card prices in pounds | Only for a user who saved a personal WhatTrack key in Settings, when that user opens a card. The set code, number, language, and if needed name of that card are sent. |
| Telegram Bot API | `api.telegram.org` | Telegram notifications and alerts | Only when Telegram settings are configured and an alert/notification is sent |
| Frankfurter | `api.frankfurter.dev` | Currency exchange rates | Currency conversion and Telegram price formatting when non-EUR values are needed |
| PokéCollector supporter registry | `pokecollector.romerg.de` | Strictly limited public supporter names, profile links, crowns, and aggregated support details | The self-hosted backend fetches the public registry when the Settings Community view is opened; there is no recurring polling |
| GitHub | `api.github.com`, `raw.githubusercontent.com`, `avatars.githubusercontent.com`, `github.com` | Community contributor data, historic rescue-donation data, GitHub avatars, project links, and release/source links | Settings community section and linked project metadata |
| Betterplace | `www.betterplace.org` | Direct animal-rescue donation campaign | Browser opens the outbound campaign link only; self-hosted instances do not call the Betterplace API |
| Cardmarket | `www.cardmarket.com` | Product/search links for cards | Browser opens outbound links only; PokéCollector does not call a Cardmarket API |

Published installations pull frontend and backend images from `ghcr.io` and PostgreSQL from Docker Hub. Building images locally, or in the release workflow, also contacts package/distribution registries such as npm and the PostgreSQL apt repository.

---

## 📚 Documentation

| Doc | Description |
|-----|-------------|
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Contributor workflow and shared card-interface guidance |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System structure, data flow, contexts, settings model |
| [`docs/BACKEND.md`](docs/BACKEND.md) | API routes, models, settings scoping, backup behavior |
| [`docs/FRONTEND.md`](docs/FRONTEND.md) | Routes, pages, components, contexts, theming, i18n |
| [`docs/CARD_SYSTEM.md`](docs/CARD_SYSTEM.md) | Public card components, variants, gallery, and extension workflow |
| [`docs/CARD_LISTS.md`](docs/CARD_LISTS.md) | Binders, planned lists, Decks, owned-copy allocation, conversions, and CSV workflows |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | GHCR images, Compose installation, updates, rollback, and release automation |
| [`docs/PWA.md`](docs/PWA.md) | Installing on iPhone, offline start, HTTPS, flags, kill switch |
| [`docs/POKEDEX.md`](docs/POKEDEX.md) | National Pokédex completion, metadata, images, routes, and Cardmarket links |
| [`docs/REVERSE_PROXY_AUTH.md`](docs/REVERSE_PROXY_AUTH.md) | Forward-auth exceptions for public profiles and binders |
| [`docs/OIDC_AUTHENTICATION.md`](docs/OIDC_AUTHENTICATION.md) | Native OIDC setup, rollout, account linking, recovery, and security notes |
| [`docs/scanner-providers.md`](docs/scanner-providers.md) | Gemini, hosted OpenAI, Anthropic Claude, Ollama, and compatible scanner-provider setup |

---

## 🔧 Configuration Reference

Most app preferences are persisted in the database and edited in Settings.
Theme is browser-local, while environment variables control bootstrap and
container-level behavior.

| Setting | Default | Notes |
|---------|---------|-------|
| Language | `en` | App UI language. Options include `en`, `fr`, `es`, `es-mx`, `it`, `pt`, `pt-br`, `pt-pt`, `de`, `nl`, `pl`, `ru`, `ja`, `ko`, `zh-tw`, `id`, `th`, `zh-cn`, and `sv`. |
| Currency | `EUR` | Per-user |
| Primary Price | `trend` | Per-user. Options: `trend`, `avg`, `avg1`, `avg7`, `avg30`, `low` |
| Multi-User Mode | `false` | Admin-only toggle |
| TCGdex Sync Languages | `en,de` | Admin-only. Controls which TCGdex set/card languages full sync fetches. Extra languages increase sync time, API calls, and database size. |
| Cross-language Price Fallback | `true` | Admin-only. Uses English exact-ID price data when the selected card language has no native public price data. |
| Cross-language Image Fallback | `true` | Admin-only. Uses English exact-ID images when the selected card language has no native public image data. |
| Show digital sets | `true` | Admin-only. Hides or shows digital-only catalogue sets. |
| Public profiles | `false` | Admin-only master switch. Trainers and individual Binders must still opt in separately. |
| Debug Mode | `false` | Admin-only. Enables downloadable backend debug logging. |
| Theme | `default` | Stored in browser local storage |
| Price Sync Interval | `30` minutes | Admin-only |
| Full Sync Interval | `5` days | Admin-only |

### Cardmarket price fields

Card prices come from the TCGdex API's Cardmarket price data and are stored in EUR. The selected primary price controls collection totals, dashboard values, analytics, binders, social stats, exports, and alerts. Currency conversion is display-only when USD is selected.

| Option | Cardmarket field | Meaning |
|--------|------------------|---------|
| Trend | `trend` / `trend-holo` | Cardmarket trend price; closest available field to a current market value, but still an aggregated API value, not a live listing price. |
| Average | `avg` / `avg-holo` | Cardmarket average sell price. This is stable and close to the historical app behavior. |
| Avg 1 Day | `avg1` / `avg1-holo` | Average over the last day; very recent, but can be noisy when few sales exist. |
| Avg 7 Days | `avg7` / `avg7-holo` | Average over the last seven days; smoother recent value. |
| Avg 30 Days | `avg30` / `avg30-holo` | Average over the last 30 days; stable, slower to react. |
| Low | `low` / `low-holo` | Lowest Cardmarket price; useful as a conservative value, often below realistic collection value. |

For holo and reverse-holo collection items, PokéCollector uses the matching `*-holo` field when available. If TCGdex reports a holo price as `0` or missing, PokéCollector treats it as unavailable and falls back to the selected non-holo Cardmarket field, then to the Cardmarket average, instead of valuing the card at €0.

---

## 🔄 Updating

PokéCollector has a built-in upgrade safety layer for existing installs: before startup migrations run on a new app version, the backend creates an automatic SQL backup in `./backups` by default. Startup stops if that automatic backup fails, unless you explicitly disable the requirement with `PRE_UPGRADE_BACKUP_REQUIRED=false`.

This automatic backup is still only a safety net. Keep creating your own manual backup before updates, especially before database major-version upgrades.

### PostgreSQL 18 upgrade

PokéCollector now uses PostgreSQL 18 for Docker installs. Existing Docker installs that still have a PostgreSQL 15 data volume must run the one-time upgrade script before recreating the database container with PostgreSQL 18. PostgreSQL cannot upgrade a major-version data directory just by changing the Docker image.

You do not need to install every intermediate PokéCollector app version first. Upgrade from your current PostgreSQL 15 install directly to this release: the script handles the database engine major-version upgrade, then the backend applies the app's cumulative startup migrations. Older installs that predate the recorded app-version setting are still treated as existing installs and backed up before those app migrations run.

Create a manual backup first while your current PostgreSQL 15 stack is still running:

```bash
backup_file="backup_$(date +%Y%m%d_%H%M%S).sql"
umask 077
docker compose exec -T postgres pg_dump -U pokemon pokemon_tcg --clean --if-exists > "$backup_file"
test -s "$backup_file"
```

Do not continue if the final check fails. The restrictive `umask` matters
because a full SQL dump can contain user settings and scanner API credentials.

Then pull the updated project files, but do not run the normal image update commands yet. Also do not run `docker compose down -v` or remove Docker volumes before the upgrade script finishes; that deletes the old database volume and leaves only your manual backup as the recovery path.

```bash
git pull
./scripts/upgrade-postgres-15-to-18.sh
```

The script stops the app services to prevent writes during the dump, creates a SQL dump from PostgreSQL 15, keeps a rollback copy of the old PostgreSQL 15 Docker volume, initializes a fresh PostgreSQL 18 volume using the PostgreSQL 18 Docker image layout, restores the dump, and pulls/starts the stack again. It asks for confirmation before changing volumes.

After the script restores PostgreSQL 18 and starts the app, the existing automatic pre-upgrade backup still runs before app startup migrations when the app version changes. That automatic backup is an extra safety net; the PostgreSQL 15 dump created by the script is the database major-version upgrade backup.

If you accidentally run `docker compose up -d --build` before the script, the PostgreSQL 18 container refuses to start when it detects old PostgreSQL data in the existing volume. Do not delete the volume. Run `./scripts/upgrade-postgres-15-to-18.sh`; if the original PostgreSQL 15 container was already stopped, the script can dump from the existing volume through a temporary PostgreSQL 15 container.

Fresh installs do not need this step. Existing installs only use the normal app update command below after this one-time PostgreSQL upgrade has completed.

### App updates

**Before updating:** installations using the bundled `changeme` database password
must rotate the stored PostgreSQL role password and update their configuration.
Editing `.env` alone is not rotation. See [Database password](docs/DEPLOYMENT.md#database-password)
for the maintenance and recovery steps. Private custom-image API clients must
send their existing bearer token; update the frontend and backend together.

The target release runs cumulative prerequisite checks, including when you skip
intermediate releases. The normal `docker compose up -d` workflow remains
supported for installation and updates; the checks run automatically. See
[Compose startup guard](docs/DEPLOYMENT.md#compose-startup-guard) for the exact
checks, error logs, limitations and rollback instructions.

PokéCollector creates an automatic SQL backup before startup migrations when an existing install starts on a new app version. This safety backup is there in case something goes wrong during an update or a migration breaks after a version change.

Automatic backups are stored in the mounted backups folder:

```text
./backups/pre_upgrade_<old-version>_to_<new-version>_<timestamp>.sql
```

By default, startup stops if this safety backup fails. This protects existing card collections before version migrations run.

> **Important:** Always create your own manual backup before updating the application. The automatic pre-upgrade backup is an extra safety net, not a replacement for a backup you control and have independently tested when practical.

```bash
backup_file="backup_$(date +%Y%m%d_%H%M%S).sql"
umask 077
docker compose exec -T postgres pg_dump -U pokemon pokemon_tcg --clean --if-exists > "$backup_file"
test -s "$backup_file"
```

Do not continue if the final check fails. Store full SQL dumps securely: they
can contain user settings and scanner API credentials.

Then update the deployment definition. For an installation created with the
Quick Start instructions:

```bash
curl -fsSL -o docker-compose.yml.new https://github.com/Git-Romer/pokecollector/releases/latest/download/docker-compose.yml &&
  mv docker-compose.yml.new docker-compose.yml
```

For controlled updates, use the exact target release tag instead of `latest`.
Do not replace your existing `.env` with the example file.

For an existing Git checkout instead, update the checkout:

```bash
git pull
```

Finally, pull and start the release images as usual:

```bash
docker compose pull && docker compose up -d
```

Compose runs the prerequisite check automatically and blocks backend startup if
it fails. The backend also checks before upgrade backups or migrations. No
separate script or manual check command is required. Fresh installations likewise
use the normal `docker compose up -d` command after configuring `.env`.

Compose may replace old containers before detecting a failed prerequisite, so
a blocked startup can mean downtime. The guard prevents migrations until its
checks pass; it does not guarantee every later migration succeeds or provide
automatic rollback.

Set `POKECOLLECTOR_VERSION` in `.env` to an exact published version when you
need a controlled deployment. Remove the override to follow the version bundled
with the downloaded Compose file during normal updates.

Database migrations run automatically on startup after the pre-upgrade backup succeeds. If you need to roll back, stop the app, switch back to the previous app version, and restore the matching SQL backup.

The restore endpoint validates `.sql` uploads, streams them to a temporary file,
and runs PostgreSQL with `ON_ERROR_STOP` inside one transaction. A failed restore
rolls back instead of leaving a partially restored database. The temporary
upload is removed afterward. See [Deployment and releases](docs/DEPLOYMENT.md)
for a complete version-pinning and rollback procedure.

---

## 🌱 Community Projects

PokéCollector is not only about the app itself. It is also about the ways collectors organize and use their collections in real life.

Big shoutout to [f0rr3stfunk](https://github.com/f0rr3stfunk) for detailed testing, bug reports, feedback, and for sharing a very cool storage box divider project for Pokémon card sets.

The dividers include set logos and space for NFC tags, so tapping a divider with a phone can open the matching set overview in PokéCollector.

Makerworld project:
https://makerworld.com/de/models/2816777-high-dividers-with-set-logo-nfc-tag#profileId-3136169

---

## ❤️ Support

If you want to support PokéCollector, you can donate directly to animal rescue through the official campaign:

https://pokecollector.romerg.de/#support

Betterplace processes the donation and forwards it to the selected animal rescue project. PokéCollector never receives the funds.

To appear in the public supporter list, donate non-anonymously and begin the public Betterplace message with `POKECOLLECTOR: Your desired name`. The website's support section also includes a no-login manual review form. Published names can be corrected or removed by contacting [info@romerg.de](mailto:info@romerg.de).

Approved supporter information is held in a private registry on the PokéCollector website server. It publishes only the versioned public projection at `https://pokecollector.romerg.de/api/v1/supporters`; pending entries, provider identifiers, suppression records, private request data, databases, and backups are never exposed. Each self-hosted PokéCollector backend validates that projection before returning it to its own browser. It keeps no persistent supporter cache and shows a temporary unavailable state instead of stale or GitHub-hosted data whenever the registry cannot be validated.

<!-- rescue-donation-total:start -->
**Historic animal-rescue donations forwarded before Betterplace:** €0.00
<!-- rescue-donation-total:end -->

Historic transfers made before the direct Betterplace campaign remain tracked in `RESCUE_DONATIONS.csv`. After updating that CSV, run `node scripts/update-rescue-donation-total.mjs` to refresh this README total.

---

## 📝 License

[GNU AGPLv3](LICENSE)
