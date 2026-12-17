# Deployment and releases

PokéCollector's normal Docker installation uses published container images. A
source checkout and local image build are optional development tools, not
installation requirements.

## Published images

Each release publishes two public multi-platform images to GitHub Container
Registry:

| Service | Image |
| --- | --- |
| Backend | `ghcr.io/git-romer/pokecollector-backend` |
| Frontend | `ghcr.io/git-romer/pokecollector-frontend` |

Both images support `linux/amd64` and `linux/arm64`. PostgreSQL continues to use
the official `postgres:18-alpine` image.

Every application release has a stable version tag such as `1.57.3`. The
Compose file downloaded from that release defaults both application services to
that exact version. A `latest` alias is also published for discovery, but it is
not the default: two separate repository tags cannot be promoted atomically, so
an interrupted promotion could briefly leave frontend and backend `latest`
pointing at different releases.

Set `POKECOLLECTOR_VERSION` in `.env` to pin or override both application
images together:

```env
POKECOLLECTOR_VERSION=1.57.3
```

## Reverse proxy client addresses

The bundled nginx container forwards the browser address in
`X-Forwarded-For`. The backend trusts that header only when the immediate peer
is the bundled frontend container, so per-client limits such as password-login
throttling apply to the browser rather than to nginx's container address.

Uvicorn matches trusted proxy addresses literally; it accepts neither CIDR
ranges nor service names. The Compose file therefore puts the services on a
dedicated `app` network with a fixed subnet, and gives the frontend a fixed
address outside the range used for the other containers:

| Variable | Purpose | Default |
| --- | --- | --- |
| `POKECOLLECTOR_NETWORK_SUBNET` | Subnet for the `app` network | `172.16.238.0/24` |
| `POKECOLLECTOR_NETWORK_IP_RANGE` | Dynamic range for the other containers | `172.16.238.0/25` |
| `POKECOLLECTOR_FRONTEND_IP` | Fixed frontend container address | `172.16.238.250` |
| `FORWARDED_ALLOW_IPS` | Uvicorn's trusted proxy addresses | `POKECOLLECTOR_FRONTEND_IP` |

On an existing installation, `docker compose up -d` creates the `app` network
and recreates the containers on it. Keep the existing database volume and bind
mounts. The previous default network may remain unused; leaving it in place is
safe. Do not run a global network prune as part of this upgrade. Custom override
files that attach services to external proxy networks must retain the `app`
network too, including on the startup-check service.

The default subnet avoids Docker's usual automatic pools, but can still overlap
another installation, a custom Docker pool, or a LAN/VPN route. Check both Docker
networks and host routes before upgrading. Each stack on one Docker host needs a
distinct subnet. Docker rejects overlapping Docker pools with
`Pool overlaps with other one on this address space`; an overlapping LAN/VPN
route can instead make existing network destinations unreachable. Network
creation is not a transactional rollback guarantee for the whole update.
Choose another unused private /24 for `POKECOLLECTOR_NETWORK_SUBNET`, set
`POKECOLLECTOR_NETWORK_IP_RANGE` to its lower half, and set
`POKECOLLECTOR_FRONTEND_IP` to an address in its upper half;
`FORWARDED_ALLOW_IPS` follows the frontend address automatically. If
`FORWARDED_ALLOW_IPS` is set explicitly and no longer contains the frontend
address, the application still serves requests, but every request then shares
the frontend's bucket, so clients are no longer distinguished.

If Authentik, Authelia, oauth2-proxy or another reverse proxy runs in front of
the bundled nginx, set `FORWARDED_ALLOW_IPS` to the frontend address plus its
address, for example `FORWARDED_ALLOW_IPS=172.16.238.250,192.0.2.10`. The backend walks the
forwarded list from the right, skipping trusted hops, and uses the first
untrusted address. Add every proxy in the chain, not only the outermost one.
Each trusted proxy must append the real connecting address or sanitize the
forwarded list; trust the actual peer addresses seen at the backend, which may
differ from public DNS addresses after Docker NAT or a tunnel. An `X-Real-IP`
header alone does not provide this chain. These settings do not automatically
configure or authenticate an external reverse proxy.

Clients sharing a public NAT address or a VPN exit still share address-based
limits. Password login allows five attempts per address and normalized username,
and twenty attempts across usernames per address in sixty seconds, including
successful logins. The general API limit remains sixty requests per address and
exact URL path per minute. This is not a per-device or per-account quota. Limits
are local to each backend process; multiple workers or replicas need a shared
ingress policy. Changing proxy trust does not remove authentication requirements.
IPv6 client literals are supported, but this Compose network is IPv4; enabling
end-to-end IPv6 networking requires separate deployment configuration.

Never set `FORWARDED_ALLOW_IPS=*` while the backend port is reachable from
outside the Compose network: a direct client could then choose its own
rate-limit bucket. Requests that do not arrive through the trusted proxy keep
their real peer address and cannot forge it with a header.

## Live webcam scanning needs a secure context

The scanner's live webcam capture mode uses the browser `getUserMedia` API,
which browsers only grant on a secure context: HTTPS, or `http://localhost`.
An installation reached over plain HTTP on a LAN IP (the default for
`docker-compose.yml` without a reverse proxy) will show the "Use webcam"
button disabled with an explanatory tooltip — the existing device-camera
("Take photo") and gallery upload capture methods are unaffected and keep
working over plain HTTP. Put PokéCollector behind a reverse proxy that
terminates TLS (see [REVERSE_PROXY_AUTH.md](REVERSE_PROXY_AUTH.md) for an
authenticating example) to enable live webcam scanning on other devices on
the network.

## Database password

This update deliberately stops bundled Compose installations that leave
`POSTGRES_PASSWORD` unset or empty. The backend also refuses an explicitly empty
password or the old bundled value `changeme` in `DATABASE_URL`, including its
URL-encoded form. It does not rotate credentials or modify database data.
Installations already using a non-default password need no password change.

**Before:** the bundled configuration could initialize PostgreSQL with a known
password. **After:** a new installation must choose its own password; an old
installation still using the default must rotate the database role password
before upgrading. Do not delete the database volume to fix startup.

### New installations

Choose a strong, unique password in a password manager and put it in the local
`.env` file as `POSTGRES_PASSWORD`. Keep the file private and out of Git. A long
random password using letters, numbers, `_` and `-` works directly in the bundled
Compose connection URL. Reserved URL characters need percent-encoding in a
custom `DATABASE_URL`, while PostgreSQL must receive the original password.
Never paste a real password into a shell command, SQL command argument, issue or
log. Start Compose normally once configured.

### Existing installations using the bundled password

Plan a short maintenance window. Complete a backup of the database and deployment
configuration through the installation's established backup system first, and
confirm how to restore it. Keep the existing volumes and application version.
The commands below assume the bundled Compose service `postgres`, database
`pokemon_tcg` and role `pokemon`; use your existing names for a customized setup.

1. Stop application traffic while rotating: `docker compose stop frontend backend`.
   Leave PostgreSQL running.
2. Open an interactive database session through your existing administrator access:
   `docker compose exec postgres psql -U pokemon -d pokemon_tcg`.
   This uses the bundled local socket. If your installation requires different
   administrator authentication, use that existing method, not a trust-auth change.
3. At the `psql` prompt, type `\password pokemon`. Enter the new password twice at
   the hidden prompts, then type `\q`. Do not replace this with an `ALTER ROLE`
   command containing the password in command arguments or command history.
4. Securely edit `POSTGRES_PASSWORD` in `.env` to the exact same new value. For a
   custom deployment, update the credential source actually used by the backend.
   **Editing `.env` alone does not change an initialized PostgreSQL role password.**
5. Run `docker compose up -d` to recreate services with the matching configuration.
   Do not use `down -v`, delete volumes or reinitialize PostgreSQL.
6. Check `docker compose ps`, inspect backend startup logs locally without sharing
   secrets, and request `/api/health` through your normal app address. The API
   response must report `status: "ok"` and the intended version. Sign in, open
   your collection and private custom-card artwork, and check one existing
   third-party API client using its normal bearer token.

PostgreSQL's image initialization variables apply to an empty data directory,
not an existing database. See the [official image documentation](https://hub.docker.com/_/postgres)
and [`psql`'s password command](https://www.postgresql.org/docs/current/app-psql.html).

### Recovery if startup fails

If `psql` never confirmed the rotation, leave the existing database and credential
configuration intact and resolve that error first. If rotation succeeded, keep
that new password in the app configuration, even if you roll the app image back.
For `password authentication failed`, the stored role password and the app's
credential source do not match. Use the same existing administrator session
method to run `\password pokemon` again and set a known matching new value, then
update the configuration and recreate the app. Do not expose the database,
disable authentication, or erase data to recover. Restore the verified backup
only when needed, following its own recovery procedure.

### Custom credential sources

A password absent from a PostgreSQL URL can be intentional: libpq can obtain it
from a passfile or a configured service, or use another administrator-approved
authentication method. Such URLs remain supported. Explicit password parameters
are checked, but this syntax-level guard does not inspect a passfile/service or
prove server-side authentication strength. Secure those sources and PostgreSQL
access rules independently. SQLite development/test URLs have no server-password
requirement. This check is not a general password-strength estimator.

<a id="guarded-compose-update"></a>

## Compose startup guard

Installation still uses `docker compose up -d`. Updates still use
`docker compose pull && docker compose up -d` after obtaining the target release's
Compose file and retaining the existing `.env`. No manual pre-check command or
host-side wrapper is needed.

Compose runs `update-check` using the target backend image and the same configured
environment. Backend startup independently calls the same cumulative guard in
`backend/services/startup_checks.py`, before upgrade backup, schema migrations or
administrator bootstrap. This remains mandatory when intermediate versions are
skipped or an older Compose file is used. A previously completed Compose check
cannot bypass the backend's own check.

### Checks that block startup

- Explicit insecure database credentials and invalid authentication configuration.
  External credential sources remain supported as described above.
- A bounded, read-only PostgreSQL connection. Standby/recovery databases, missing
  migration-schema privileges and missing ownership of core app tables are refused.
  Use the application owner role, not blanket superuser permissions.
- In SSO-only mode, an existing active administrator linked to the configured issuer.
  A fresh or older schema without the required identity tables must first start in
  `AUTH_MODE=mixed`, complete migrations and link its administrator. The check never
  creates accounts or contacts the identity provider. The same administrator rule
  is checked again after migrations using the shared implementation.
- When the existing upgrade-backup policy calls for a required backup, `pg_dump`
  must be available and its major version must be at least the server's version.
  Backend startup also checks its actual backup mount's directory/access metadata.
  The Compose check has no data mounts and cannot certify that destination.

The guard only inspects state: it does not migrate tables, bootstrap accounts,
rotate credentials, create a signing key, run the scheduler, prune backups or
perform the actual backup. Connection and statement deadlines are ten seconds;
`pg_dump --version` has a five-second deadline. Driver details are suppressed to
avoid leaking credentials. A directory permission check cannot prove a later
write will work; the actual required backup must still succeed before migrations.
Existing enabled/required/retention backup settings keep their meaning. Optional
backup readiness failures warn instead of becoming mandatory requirements.

### Warnings and logs

Backend startup warns about an apparently unavailable persistent session-signing
key location, low data-filesystem free space (a 64 MiB warning threshold, not a
startup requirement), and a target app version older than the last successful
version recorded in the database. Existing explicit-key and ephemeral-key fallback
behavior remains unchanged. Filesystem warnings describe the backend's view, not
all Docker-host or PostgreSQL storage. Optional caches, catalogue/price services,
scanners and notifications are not new global startup blockers.

A failed Compose check prints `UPDATE BLOCKED` and exits nonzero. Read
`docker compose logs update-check` and `docker compose logs backend` for the
specific prerequisite and recovery guidance. There is no new email, push or
in-app failure notification. Fix the issue and repeat the normal Compose command.

### Limits and recovery

Before updating, complete a backup using your established backup system and retain
the previous frontend/backend version and matching deployment files. The automatic
upgrade backup is an additional safety net, not proof of independently tested
restore coverage. The PostgreSQL major-version/data-directory guard stays in the
PostgreSQL container because the backend cannot inspect that volume safely.

Compose may replace or stop old app containers before a prerequisite fails. A
blocked startup can therefore mean downtime; this is not a pre-replacement
transaction or automatic rollback. No migrations run until the guard passes, but
a pass does not prove every later migration will succeed. Metadata permission
checks cover core app tables, not every possible future DDL operation. This does
not audit PostgreSQL access rules: trust/certificate authentication can accept a
connection without checking a supplied password.

To recover, inspect the logs first. Retain any successfully rotated database
password. Restore the previous app version and matching deployment files if
compatible; do not downgrade PostgreSQL or delete its volume. Later schema changes
may prevent image-only rollback. Follow release compatibility guidance and restore
the verified backup through its established procedure if necessary. Administrators
can override containers and commands, so this is not a host security boundary.
Customized deployments must supply the same configuration and any required
read-only credential files to the check and backend.

Future startup prerequisites belong in the shared guard and its focused tests.
Keep version-applicable checks cumulative; do not remove a prerequisite merely
because a release was skipped. Keep state-changing work in its existing ordered
startup phase after the guard.

## External API access and private artwork

API host bindings and ports are unchanged. External scripts and third-party
applications can continue using the intended public API address and their bearer
tokens. Use HTTPS for internet access. Network reachability never substitutes
for authentication or user-level permissions. Public internet installations must
use login-required mode; the existing no-login single-user/recovery mode remains
available for intentionally trusted local setups and is not changed here.

Private custom-card images now require the same authenticated owner access as
custom-card data. Shared templates remain available to signed-in users. The web
app fetches protected artwork with an `Authorization: Bearer ...` header and
renders a temporary Blob URL, releasing it when the image changes or unmounts.
No token is placed in an image URL or added as a new browser authentication cookie.
Third-party clients reading private custom images must send their existing bearer
token too; a bare private image URL is no longer sufficient. Ordinary public
catalogue artwork and explicitly public collection binders remain viewable.
Public custom artwork is checked against the live global sharing, profile and
binder opt-ins on every request; withdrawing sharing blocks subsequent anonymous
requests. Private artwork is not stored in shared HTTP caches or the worker's
public image cache. Users who enable offline collection storage can save it in
account-scoped device storage. Logout, switching accounts, disabling offline
storage or Reset removes those copies. Online image requests still recheck
authorization; offline devices cannot learn about remote revocation until reconnecting.

Already downloaded images cannot be recalled. No scheduler settings, user modes,
API bindings or database credentials are changed automatically by this update.

## Advanced Holo publisher

Advanced Holo is off by default per user. Released frontend images use the public publisher at `https://pokecollector.romerg.de`, allowed by the shipped Nginx Content Security Policy. The publisher must explicitly allow the app's requesting origin for public reads; enabling the setting does not grant publication, storage or admin access. If no matching verified design is available, or the origin is not allowed, the ordinary appearance stays in place.

For a source build, `VITE_HOLO_EFFECTS_API_BASE_URL` is a frontend Docker build argument, also forwarded by `docker-compose.build.yml`. Leave it unset for the official publisher; set it to an explicitly empty value for a trusted same-origin development proxy. For example, `VITE_HOLO_EFFECTS_API_BASE_URL= docker compose -f docker-compose.yml -f docker-compose.build.yml build frontend` builds the same-origin client. FastAPI does not provide publisher routes, so this requires the development proxy to route `/api/holo/` to the dashboard separately.

An alternative publisher requires rebuilding the frontend and explicitly adding that exact origin to Nginx `connect-src`, plus the app origin in the publisher's public-read CORS allowlist. Never inject arbitrary runtime values into CSP. Setting a runtime environment variable on a published frontend container does not change its compiled bundle. Trusted HTTPS and browser SHA-256 verification remain required.

## Install without cloning the repository

```bash
mkdir pokecollector
cd pokecollector
curl -fsSL -o docker-compose.yml.new https://github.com/Git-Romer/pokecollector/releases/latest/download/docker-compose.yml
mv docker-compose.yml.new docker-compose.yml
curl -fsSL -o .env.new https://github.com/Git-Romer/pokecollector/releases/latest/download/pokecollector.env.example
mv .env.new .env
```

Set a secure `POSTGRES_PASSWORD` in `.env`. `JWT_SECRET_KEY` may be set
explicitly or left empty so the backend creates a strong key under
`./data/auth`. Then start the stack:

```bash
mkdir -p data/pokedex-images backups
docker compose pull
docker compose up -d
```

The published frontend image applies `PUBLIC_MODE` when the container starts,
so public/private SEO behavior does not require a different frontend build.

### Service worker flags, headers and rollback

The frontend image also applies `PWA_ENABLED` and `OFFLINE_QUEUE_ENABLED` at
start (both default to off; see [`PWA.md`](PWA.md)). Entry-point scripts in
`/docker-entrypoint.d/` run in name order: `40-configure-public-mode.sh` resets
`index.html` from its template, then `45-configure-pwa.sh` selects `/sw.js` and
adds the flags meta tag, so restarts never accumulate edits.

nginx sends `Cache-Control: no-cache` for `/sw.js`, `/sw.real.js`, `/sw.kill.js`,
`/index.html`, `/manifest.json` and SPA routes, and a one-year `immutable` header for
hashed assets. A reverse proxy in front must not cache `/sw.js`; with Nginx Proxy
Manager turn **Cache Assets** off for the host.

To roll back a bad service worker (the kill switch), set `PWA_ENABLED=false` and recreate the
frontend container: phones replace the worker with a kill worker on their next
update check. Reverting to the previous image tag also works.

### Push notification key

Web push (see [`PWA.md`](PWA.md)) signs with a private key stored at
`./data/auth/vapid_private.pem` (or `VAPID_PRIVATE_KEY`). It is a file, not a database
row, so SQL dumps and the backups in `./backups` do not contain it: include
`./data/auth` in your file backups. If it is lost, a new key is created and everyone
turns notifications on again. `VAPID_SUBJECT` can set a contact URL or `mailto:`.

## Update

First create and retain a manual database backup:

```bash
backup_file="backup_$(date +%Y%m%d_%H%M%S).sql"
umask 077
docker compose exec -T postgres pg_dump -U pokemon pokemon_tcg --clean --if-exists > "$backup_file"
test -s "$backup_file"
```

Do not continue if the final check fails. Full SQL dumps can contain user
settings and scanner API credentials, so keep the restrictive permissions and
store the file securely.

For a no-clone installation, download the newest Compose definition safely:

```bash
curl -fsSL -o docker-compose.yml.new https://github.com/Git-Romer/pokecollector/releases/latest/download/docker-compose.yml
mv docker-compose.yml.new docker-compose.yml
docker compose pull
docker compose up -d
```

Confirm that the services are running and the backend responds. Replace port
`8000` if `BACKEND_PORT` is customized:

```bash
docker compose ps
curl -fsS http://localhost:8000/api/health
```

For an installation backed by a Git checkout, run `git pull` before the two
Compose commands. Existing PostgreSQL 15 installations must first follow the
one-time procedure in `scripts/upgrade-postgres-15-to-18.sh`, as described in
the README.

Before startup migrations run for a new application version, the backend also
creates a full automatic SQL dump in `./backups`. Startup stops before migration
when that safety backup fails unless `PRE_UPGRADE_BACKUP_REQUIRED=false` was
explicitly selected.

## Roll back

1. Retain the failed/current database state for diagnosis, then stop frontend
   and backend writes while leaving PostgreSQL running.
2. Set `POKECOLLECTOR_VERSION` to the previous release version.
3. Restore the matching pre-upgrade/full SQL backup when the newer version ran
   database migrations.
4. Pull and restart both application services together.

```bash
docker compose stop frontend backend
docker compose exec -T postgres psql --set ON_ERROR_STOP=on --single-transaction -U pokemon -d pokemon_tcg < backup.sql
docker compose pull backend frontend
docker compose up -d
```

The Settings restore action accepts `.sql` files, streams the upload into a
temporary file, and executes it with PostgreSQL `ON_ERROR_STOP` in a single
transaction. Any statement failure rolls back the complete restore, and the
temporary upload is deleted afterward. After a successful restore the app also
clears its stored idempotency keys; after a manual `psql` restore, run
`DELETE FROM idempotency_keys;` yourself so a retried request cannot be
mistaken for one that was already applied.

Selective backup groups are useful for targeted exports, but they may depend on
rows outside their group and do not currently include every newer feature
table. Full backups are the recovery and upgrade format.

## Local development images

Contributors can build from source with the checked-in override:

```bash
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

Use both `-f` arguments for later lifecycle commands. A plain
`docker compose up` returns to the published GHCR images. See
[`CONTRIBUTING.md`](../CONTRIBUTING.md) for the development workflow.

## Automated release flow

`.github/workflows/release.yml` starts when `VERSION` changes on `main` and may
also be dispatched manually. It:

1. validates that the repository version sources agree;
2. creates or reuses a recoverable draft release;
3. builds frontend and backend for `amd64` and `arm64` in parallel;
4. publishes exact-version images and verifies anonymous access;
5. promotes the current version to `latest`;
6. uploads `docker-compose.yml` and `pokecollector.env.example`; and
7. publishes the GitHub release only after the images and assets succeed.

The workflow uses one release-wide concurrency group. A rerun can reuse valid
versioned images, repair assets with `--clobber`, and finish an incomplete draft.
If the default branch has already advanced to a newer version, recovery of the
older release does not replace the mutable `latest` pointers.

Normal future releases require no package-visibility interaction. Repository
Actions permissions and public GHCR package visibility are persistent settings.
Intervention is only expected after a build/release failure, a change to the
external Actions allowlist, or another explicit infrastructure change.
