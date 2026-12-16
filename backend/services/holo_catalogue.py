"""Bounded, cached read of the owner's public effect catalogue.

The publisher owns per-card availability. This module has no card allowlist,
Malie client, authentication, settings mutation, or import/publication operation.
"""
import json
import os
import re
from threading import Lock
from time import monotonic
from types import MappingProxyType
from urllib.parse import urlsplit

import httpx

MAX_BYTES = 4 * 1024 * 1024


class CatalogueUnavailable(RuntimeError):
    pass


class CatalogueEntries(tuple):
    """Immutable rows with one lookup index per publisher refresh, not per card."""
    def __new__(cls, rows=()):
        value = super().__new__(cls, rows)
        index = {}
        for row in value:
            key = row['cardId'], row['language'], row['finish']
            index.setdefault(key, set()).add(row['foilProfile'])
        value._profiles = MappingProxyType({key: frozenset(profiles) for key, profiles in index.items()})
        return value

    def profiles_for(self, card_id, language, finish):
        return self._profiles.get((card_id, language, finish), frozenset())


def _read_public_list():
    origin = os.environ.get('HOLO_EFFECTS_API_BASE_URL', 'https://pokecollector.romerg.de').rstrip('/')
    url = urlsplit(origin)
    if (url.scheme not in {'http', 'https'} or not url.netloc or url.username
            or url.password or url.path or url.query or url.fragment):
        raise CatalogueUnavailable('Invalid configured publisher origin')
    started = monotonic()
    with httpx.Client(timeout=5, follow_redirects=False) as client:
        with client.stream('GET', origin + '/api/holo/list',
                           headers={'Accept': 'application/json'}) as response:
            response.raise_for_status()
            if response.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
                raise CatalogueUnavailable('Publisher did not return JSON')
            body = bytearray()
            for chunk in response.iter_bytes():
                if len(body) + len(chunk) > MAX_BYTES or monotonic() - started > 5:
                    raise CatalogueUnavailable('Publisher response exceeds bounds')
                body.extend(chunk)
    return json.loads(body)


def _validated_entries(payload):
    if (not isinstance(payload, dict) or set(payload) != {'schemaVersion', 'entries'}
            or payload['schemaVersion'] != 1 or not isinstance(payload['entries'], list)):
        raise CatalogueUnavailable('Invalid publisher catalogue')
    rows, seen = [], set()
    fields = {'cardId', 'language', 'finish', 'foilProfile', 'baseImageSha256', 'revision', 'version'}
    for row in payload['entries']:
        if not isinstance(row, dict) or set(row) != fields:
            raise CatalogueUnavailable('Invalid publisher entry')
        if (not isinstance(row['cardId'], str)
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}', row['cardId'])
                or row['language'] not in {'en', 'de'} or row['finish'] not in {'holo', 'reverse'}
                or not isinstance(row['foilProfile'], str)
                or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', row['foilProfile'])
                or not isinstance(row['baseImageSha256'], str)
                or not re.fullmatch(r'[a-f0-9]{64}', row['baseImageSha256'])
                or type(row['revision']) is not int or row['revision'] < 1
                or not isinstance(row['version'], str)
                or not re.fullmatch(r'r' + str(row['revision'])
                    + r'-[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}',
                    row['version'], flags=re.IGNORECASE)):
            raise CatalogueUnavailable('Invalid publisher identity')
        key = (row['cardId'], row['language'], row['finish'], row['foilProfile'])
        if key in seen:
            raise CatalogueUnavailable('Ambiguous duplicate publisher effect')
        seen.add(key)
        rows.append(MappingProxyType(dict(row)))
    return CatalogueEntries(rows)


class PublishedCatalogue:
    def __init__(self, *, reader=_read_public_list, clock=monotonic, ttl=300):
        self.reader, self.clock, self.ttl = reader, clock, ttl
        self._rows, self._expires, self._error = CatalogueEntries(), 0, None
        self._lock = Lock()

    def entries(self, *, strict=False):
        with self._lock:
            if self.clock() >= self._expires:
                try:
                    self._rows = _validated_entries(self.reader())
                    self._error = None
                    self._expires = self.clock() + self.ttl
                except (httpx.HTTPError, ValueError, TypeError, CatalogueUnavailable) as exc:
                    self._rows = CatalogueEntries()
                    self._error = exc
                    # Suppress a request storm, not an unattended request retry loop.
                    self._expires = self.clock() + 5
            if strict and self._error is not None:
                raise CatalogueUnavailable('Published effects are temporarily unavailable') from self._error
            return self._rows


published_catalogue = PublishedCatalogue()
