import os
from pathlib import Path


def read_app_version() -> str:
    """Read the release version from the repository VERSION file."""
    env_version = os.environ.get("APP_VERSION")
    if env_version:
        return env_version

    for candidate in (
        Path(__file__).resolve().parents[2] / "VERSION",
        Path(__file__).resolve().parents[1] / "VERSION",
        Path("/app/VERSION"),
    ):
        try:
            version = candidate.read_text(encoding="utf-8").strip()
            if version:
                return version
        except OSError:
            continue
    return "0.0.0"
