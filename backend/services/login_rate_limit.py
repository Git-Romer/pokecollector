"""Per-client password-login throttling.

The login endpoint is limited twice:

* per resolved client address, so one client cannot spray many usernames;
* per client address and normalised username, so a lockout for one account
  does not spend another account's budget and one username's failures do not
  block a different username from the same client.

The client address is the ASGI client scope. The server replaces it with the
forwarded address only when the immediate peer is a trusted proxy
(``FORWARDED_ALLOW_IPS``); a request from anywhere else cannot choose its
bucket with an ``X-Forwarded-For`` header.

Like the OIDC route limits, this is a per-process fixed window: it is a cheap
local brake, not a shared quota across backend workers or replicas. A
deployment that scales the backend process count must enforce a shared limit
at its ingress as well.

The limiter never logs usernames, addresses or request bodies.
"""

from __future__ import annotations

import hashlib
import ipaddress

import math
import threading
import time
import unicodedata

LOGIN_RATE_WINDOW_SECONDS = 60.0
LOGIN_ATTEMPTS_PER_USERNAME = 5
LOGIN_ATTEMPTS_PER_CLIENT = 20

# The key store is bounded so a distributed spray cannot grow it without limit.
# Once it is full, expired entries are reclaimed with a bounded scan; a request
# that would add a new key while the store is still full is refused rather than
# evicting a live window (eviction would let a spray reset its own budgets).
MAX_TRACKED_LOGIN_KEYS = 8192


# A username key is a digest, so these only bound the text normalised per
# request; the login form body itself is already capped at 8 KiB.
MAX_USERNAME_INPUT_CHARS = 512
MAX_CLIENT_INPUT_CHARS = 64


def normalize_username(username: object) -> str:
    """Return the canonical username used for rate-limit identity.

    Unicode compatibility forms, surrounding whitespace and case are folded so
    trivial spelling variants of one attempted name share a single budget.
    """
    if not isinstance(username, str):
        return ""
    normalized = unicodedata.normalize("NFKC", username[:MAX_USERNAME_INPUT_CHARS])
    return normalized.strip().casefold()


def normalize_client_address(host: object) -> str:
    """Return a canonical client address, or a stable placeholder.

    The server supplies an IP literal for a real connection. The fallback keeps
    a missing address in one shared bucket instead of letting it bypass limits.
    """
    if not isinstance(host, str) or not host:
        return "unknown"
    candidate = host.strip()
    try:
        return ipaddress.ip_address(candidate).compressed
    except ValueError:
        # A test client or a non-IP transport may provide a hostname.
        return candidate[:MAX_CLIENT_INPUT_CHARS] or "unknown"


def request_client_address(request) -> str:
    """Resolve the client address the server attributed to this request."""
    client = getattr(request, "client", None)
    return normalize_client_address(getattr(client, "host", None))


def _username_digest(username: object) -> str:
    normalized = normalize_username(username)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class LoginRateDecision:
    """Whether this attempt may proceed, and how long until a retry can."""

    __slots__ = ("allowed", "retry_after")

    def __init__(self, allowed: bool, retry_after: int = 0) -> None:
        self.allowed = allowed
        self.retry_after = retry_after

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return f"LoginRateDecision(allowed={self.allowed!r}, retry_after={self.retry_after!r})"


class LoginRateLimiter:
    """Thread-safe fixed-window limiter keyed by client and username."""

    def __init__(
        self,
        *,
        window_seconds: float = LOGIN_RATE_WINDOW_SECONDS,
        attempts_per_username: int = LOGIN_ATTEMPTS_PER_USERNAME,
        attempts_per_client: int = LOGIN_ATTEMPTS_PER_CLIENT,
        max_keys: int = MAX_TRACKED_LOGIN_KEYS,
        clock=time.monotonic,
    ) -> None:
        self._window = float(window_seconds)
        self._per_username = int(attempts_per_username)
        self._per_client = int(attempts_per_client)
        self._max_keys = int(max_keys)
        self._clock = clock
        self._lock = threading.Lock()
        self._windows: dict[tuple, list[float]] = {}

    def check(self, client: str, username: object) -> LoginRateDecision:
        """Record one attempt, or refuse it when either budget is exhausted."""
        now = self._clock()
        client_key = ("client", client)
        identity_key = ("identity", client, _username_digest(username))

        with self._lock:
            needed = sum(key not in self._windows for key in (client_key, identity_key))
            self._reclaim_expired(now, needed)
            if len(self._windows) + needed > self._max_keys:
                # Reserve both keys together; never overrun capacity or evict
                # a live window to admit a new client.
                return LoginRateDecision(False, max(1, math.ceil(self._window)))

            client_stamps = self._recent(client_key, now)
            identity_stamps = self._recent(identity_key, now)

            if len(client_stamps) >= self._per_client:
                self._windows[client_key] = client_stamps
                return LoginRateDecision(
                    False, self._retry_after(client_stamps, now)
                )
            if len(identity_stamps) >= self._per_username:
                self._windows[identity_key] = identity_stamps
                return LoginRateDecision(
                    False, self._retry_after(identity_stamps, now)
                )

            client_stamps.append(now)
            identity_stamps.append(now)
            self._windows[client_key] = client_stamps
            self._windows[identity_key] = identity_stamps
            return LoginRateDecision(True)

    def reset(self) -> None:
        """Discard all windows. Tests use this between independent cases."""
        with self._lock:
            self._windows.clear()

    def _recent(self, key: tuple, now: float) -> list[float]:
        return [stamp for stamp in self._windows.get(key, ()) if now - stamp < self._window]

    def _retry_after(self, stamps: list[float], now: float) -> int:
        # The oldest recorded attempt must leave the window before a slot
        # frees up. Keep at least one second so Retry-After is actionable.
        return max(1, math.ceil(self._window - (now - stamps[0])))

    def _reclaim_expired(self, now: float, needed: int) -> None:
        if len(self._windows) + needed <= self._max_keys:
            return
        cutoff = now - self._window
        # Inspect at most the bounded store, not repeatedly the same live
        # prefix. Stop as soon as both new keys have room.
        for key in list(self._windows):
            stamps = self._windows.get(key)
            if not stamps or stamps[-1] <= cutoff:
                self._windows.pop(key, None)
                if len(self._windows) + needed <= self._max_keys:
                    return


password_login_limiter = LoginRateLimiter()
