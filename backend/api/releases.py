"""Authenticated access to cached public GitHub release notes."""
from fastapi import APIRouter, Depends, Query
from api.auth import get_current_user
from models import User
from services.app_version import read_app_version
from services.github_releases import release_cache, version_key

router = APIRouter()


@router.get("/")
def get_release_notes(
    since: str | None = Query(default=None, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32),
    current_user: User = Depends(get_current_user),
):
    current_version = read_app_version()
    current = version_key(current_version)
    previous = version_key(since) if since else None
    published = release_cache.get(current_version)
    entries = [entry for entry in published
               if version_key(entry["version"]) <= current
               and (previous is None or version_key(entry["version"]) > previous)]
    return {"current_version": current_version,
            "current_release_available": any(entry["version"] == current_version and entry["highlights"].get("en") for entry in published),
            "releases": entries}
