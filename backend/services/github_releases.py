"""Public GitHub releases with bounded HTTP, conditional requests and a last-good cache."""
import json
import logging
import os
from pathlib import Path
import re
import tempfile
import threading
import time

import httpx

REPOSITORY = "Git-Romer/pokecollector"
API_URL = f"https://api.github.com/repos/{REPOSITORY}/releases"
MAX_BYTES = 8 * 1024 * 1024
MAX_PAGES = 20
logger = logging.getLogger(__name__)


def version_key(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or len(value) > 32:
        raise ValueError("Expected a major.minor.patch version")
    parts = value.split(".")
    if len(parts) != 3 or any(not part.isascii() or not part.isdecimal() for part in parts):
        raise ValueError("Expected a major.minor.patch version")
    major, minor, patch = (int(part) for part in parts)
    return major, minor, patch


def parse_release(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        raise ValueError("Invalid release entry")
    tag = raw.get("tag_name", "")
    if raw.get("draft") or raw.get("prerelease") or not isinstance(tag, str) or not tag.startswith("v"):
        return None
    try:
        version_key(tag[1:])
    except ValueError:
        return None
    body = raw.get("body") or ""
    if not isinstance(body, str) or len(body) > 65536:
        raise ValueError("Invalid release body")
    clean = re.sub(r"<!--[\s\S]*?-->", "", body.replace("\r\n", "\n"))
    section = re.search(r"^## Release notes[ \t]*\n([\s\S]*?)(?=^## |\Z)", clean, re.M)
    highlights = {}
    if section:
        bullets = re.findall(r"^[-*] (.+)$", section[1], re.M)
        if bullets:
            highlights["en"] = bullets
    if not highlights.get("en"):
        fallback = re.sub(r"^#{1,6}\s+", "", clean, flags=re.M).strip()[:500]
        highlights["en"] = re.findall(r"^[-*] (.+)$", clean, re.M)[:12] or ([fallback] if fallback else [])
    notes = {"en": body}
    version = tag[1:]
    return {"version": version, "highlights": highlights, "notes": notes,
            "published_at": raw.get("published_at"),
            "url": f"https://github.com/{REPOSITORY}/releases/tag/{tag}"}


class GitHubReleases:
    def __init__(self, path=None, *, transport=None, clock=time.time):
        self.path = Path(path or os.environ.get("POKECOLLECTOR_RELEASE_CACHE", "/app/data/cache/github-releases.json"))
        self.transport, self.clock = transport, clock
        self.lock = threading.Lock()
        self.pages, self.fetched_at, self.retry_at = [], 0, 0
        self._load()

    def _load(self):
        try:
            if self.path.stat().st_size > MAX_BYTES:
                return
            snapshot = json.loads(self.path.read_text(encoding="utf-8"))
            if snapshot.get("repository") != REPOSITORY or snapshot.get("schema") != 1:
                return
            pages = snapshot["pages"]
            if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
                return
            validated = []
            for page in pages:
                if not isinstance(page["more"], bool) or not isinstance(page["items"], list) or len(page["items"]) > 100:
                    return
                etag = page.get("etag")
                if etag is not None and (not isinstance(etag, str) or len(etag) > 256 or "\r" in etag or "\n" in etag):
                    return
                items = []
                for entry in page["items"]:
                    version_key(entry["version"])
                    parsed = parse_release({"tag_name": "v" + entry["version"], "body": entry["notes"]["en"], "published_at": entry.get("published_at")})
                    items.append(parsed)
                validated.append({"items": items, "more": page["more"], "etag": etag})
            if pages[-1]["more"]:
                return
            fetched = float(snapshot["fetched_at"])
            if not 0 <= fetched <= self.clock():
                return
            self.pages, self.fetched_at = validated, fetched
        except (OSError, ValueError, TypeError, KeyError):
            pass  # A missing or corrupt disposable cache must not prevent startup.

    def _save(self):
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, prefix=".github-releases-", suffix=".tmp", delete=False) as handle:
                temporary = Path(handle.name)
                json.dump({"schema": 1, "repository": REPOSITORY, "fetched_at": self.fetched_at, "pages": self.pages}, handle)
            temporary.replace(self.path)
        except OSError:
            logger.warning("Cannot persist the public release cache; retaining it in memory")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _entries(self):
        entries = {item["version"]: item for page in self.pages for item in page["items"]}
        return sorted(entries.values(), key=lambda entry: version_key(entry["version"]), reverse=True)

    def _refresh(self):
        pages, total = [], 0
        deadline = time.monotonic() + 15
        with httpx.Client(timeout=5, follow_redirects=False, transport=self.transport) as client:
            for index in range(MAX_PAGES):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError("Release refresh deadline exceeded")
                headers = {"Accept": "application/vnd.github+json", "User-Agent": "PokeCollector release notes", "X-GitHub-Api-Version": "2022-11-28"}
                old = self.pages[index] if index < len(self.pages) else None
                if old and old.get("etag"):
                    headers["If-None-Match"] = old["etag"]
                with client.stream("GET", API_URL, params={"per_page": 100, "page": index + 1}, headers=headers, timeout=min(5, remaining)) as response:
                    if response.status_code in (403, 429):
                        try:
                            retry = max(float(response.headers.get("Retry-After", 0)), float(response.headers.get("X-RateLimit-Reset", 0)) - self.clock())
                            self.retry_at = self.clock() + max(300, min(retry, 86400))
                        except ValueError:
                            pass
                    if response.status_code == 304 and old is not None:
                        page = old
                    else:
                        response.raise_for_status()
                        chunks = []
                        for chunk in response.iter_bytes():
                            total += len(chunk)
                            if total > MAX_BYTES or time.monotonic() > deadline:
                                raise ValueError("Release response exceeds bounded refresh")
                            chunks.append(chunk)
                        raw = json.loads(b"".join(chunks))
                        if not isinstance(raw, list) or len(raw) > 100:
                            raise ValueError("Invalid release page")
                        items = [item for entry in raw if (item := parse_release(entry)) is not None]
                        page = {"items": items, "etag": response.headers.get("etag"), "more": len(raw) == 100}
                pages.append(page)
                if not page["more"]:
                    self.pages, self.fetched_at = pages, self.clock()
                    self.retry_at = 0
                    self._save()
                    return
        raise ValueError("Release pagination incomplete")

    def get(self, current_version):
        entries = self._entries()
        ttl = 3600 if any(entry["version"] == current_version and entry["highlights"].get("en") for entry in entries) else 300
        if self.clock() < self.retry_at or (self.pages and self.clock() - self.fetched_at < ttl):
            return entries
        if not self.lock.acquire(blocking=False):
            return entries
        try:
            # Recheck after acquiring the lock: another request may have refreshed it.
            if self.clock() < self.retry_at or (self.pages and self.clock() - self.fetched_at < ttl):
                return self._entries()
            self._refresh()
        except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError):
            self.retry_at = max(self.retry_at, self.clock() + 300)
            logger.warning("GitHub release notes unavailable; retaining last-good public notes")
        finally:
            self.lock.release()
        return self._entries()


release_cache = GitHubReleases()
