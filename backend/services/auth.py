import fcntl
import hashlib
import hmac
import logging
import os
import re
import secrets
import tempfile
from datetime import datetime, timedelta

import bcrypt
from joserfc import jwt
from joserfc.errors import InvalidClaimError
from joserfc.jwk import OctKey
from joserfc.jwt import JWTClaimsRegistry
from sqlalchemy.orm import Session

from models import User, UserSetting

logger = logging.getLogger(__name__)


def _default_secret_file() -> str:
    return os.getenv(
        "JWT_SECRET_FILE",
        os.path.join(os.getenv("DATA_DIR", "/app/data"), "auth", "jwt_secret.key"),
    )


def resolve_jwt_secret() -> str:
    """Resolve the JWT signing key.

    An explicitly configured JWT_SECRET_KEY wins. It is rejected when blank, because
    docker-compose passes it through as `${JWT_SECRET_KEY:-}` (present but empty) and
    `os.getenv(key, fallback)` only uses the fallback when the variable is *absent*, not
    when it is empty. That made the effective HMAC key the empty string on stock Compose
    installs, so anyone could forge a valid admin token. When no key is configured, a
    strong one is generated and persisted to a file so it survives restarts; if the file
    cannot be written, an ephemeral key is used (unforgeable, but sessions reset on
    restart) rather than falling back to a predictable value.
    """
    configured = os.getenv("JWT_SECRET_KEY")
    if configured and configured.strip():
        return configured

    if configured is not None and not configured.strip():
        logger.warning(
            "JWT_SECRET_KEY is set but empty; ignoring it. Set a non-empty value, or "
            "leave it unset to use a generated, persisted key."
        )

    secret_file = _default_secret_file()
    secret_dir = os.path.dirname(secret_file) or "."
    tmp_path = None
    try:
        os.makedirs(secret_dir, mode=0o700, exist_ok=True)

        # Multiple workers can start at the same time. Serialize the read/create path so
        # every worker uses the same key instead of racing through a shared fixed temp file.
        lock_path = f"{secret_file}.lock"
        lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)

            if os.path.exists(secret_file):
                with open(secret_file, "r", encoding="utf-8") as fh:
                    existing = fh.read().strip()
                if existing:
                    return existing

            new_secret = secrets.token_urlsafe(48)
            tmp_fd, tmp_path = tempfile.mkstemp(prefix=".jwt_secret.", dir=secret_dir)
            try:
                os.fchmod(tmp_fd, 0o600)
                with os.fdopen(tmp_fd, "w", encoding="utf-8") as fh:
                    tmp_fd = None
                    fh.write(new_secret)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.replace(tmp_path, secret_file)
                tmp_path = None
            finally:
                if tmp_fd is not None:
                    os.close(tmp_fd)
                if tmp_path is not None:
                    try:
                        os.unlink(tmp_path)
                    except FileNotFoundError:
                        pass

            logger.info("Generated and persisted a JWT signing key at %s", secret_file)
            return new_secret
        finally:
            os.close(lock_fd)
    except OSError as exc:
        logger.warning(
            "Could not persist a JWT signing key (%s); using an ephemeral one. Set "
            "JWT_SECRET_KEY to a fixed value so sessions survive restarts.",
            exc,
        )
        return secrets.token_urlsafe(48)


SECRET_KEY = resolve_jwt_secret()
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days


def secret_fingerprint(namespace: str, material: str) -> str:
    """Create a stable, non-reversible identifier using the resolved server secret."""
    scoped = f"{namespace}\0{material}".encode()
    return hmac.new(SECRET_KEY.encode(), scoped, hashlib.sha256).hexdigest()


# bcrypt modular-crypt hashes: $2a$/$2b$/$2y$, two-digit cost, 53-character salt+digest.
# This is a structural format check for policy decisions; it never proves that the
# operator knows the password or that the hash verifies a particular value.
_BCRYPT_HASH_RE = re.compile(r"^\$2[aby]\$\d{2}\$[./A-Za-z0-9]{53}$")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def has_valid_password_hash(hashed_password: str | None) -> bool:
    """True when a stored value is a syntactically valid bcrypt password hash."""
    return bool(
        isinstance(hashed_password, str) and _BCRYPT_HASH_RE.match(hashed_password)
    )


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """Verify a password, returning False for absent or malformed hashes.

    SSO-only accounts store ``NULL`` and legacy rows can contain a malformed
    value; neither may crash password login or password-change endpoints.
    """
    if not isinstance(plain_password, str) or not plain_password:
        return False
    if not isinstance(hashed_password, str) or not has_valid_password_hash(
        hashed_password
    ):
        return False
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), hashed_password.encode("utf-8")
        )
    except (TypeError, ValueError):
        return False


def create_access_token(data: dict, expires_delta: timedelta = None) -> str:
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode({"alg": ALGORITHM}, to_encode, OctKey.import_key(SECRET_KEY), algorithms=[ALGORITHM])


def decode_token(token: str) -> dict:
    decoded = jwt.decode(token, OctKey.import_key(SECRET_KEY), algorithms=[ALGORITHM])
    # Signature verification alone does not validate expiration or other claims.
    JWTClaimsRegistry().validate(decoded.claims)
    # Application sessions have no audience. Preserve the previous decoder's
    # rejection of tokens addressed to another application.
    if decoded.claims.get("aud") is not None:
        raise InvalidClaimError("aud")
    return decoded.claims


INITIAL_ADMIN_PASSWORD_FILENAME = "initial_admin_password"


def _auth_data_dir() -> str:
    """Directory that holds authentication material (the JWT key lives here too).

    ``AUTH_DIR`` lets a custom deployment relocate it; otherwise it follows the
    JWT secret file, which defaults to ``<DATA_DIR>/auth``.
    """
    configured = (os.getenv("AUTH_DIR") or "").strip()
    if configured:
        return configured
    return os.path.dirname(_default_secret_file()) or "."


def _initial_admin_password_path() -> str:
    return os.path.join(_auth_data_dir(), INITIAL_ADMIN_PASSWORD_FILENAME)


def _write_initial_admin_password(password: str) -> str:
    """Store a generated bootstrap password in a new mode-0600 file.

    Uses an exclusive create, so an existing file is never overwritten. Raises
    ``FileExistsError`` when the path already exists and ``OSError`` when the
    directory or file cannot be written.
    """
    auth_dir = _auth_data_dir()
    os.makedirs(auth_dir, mode=0o700, exist_ok=True)
    path = _initial_admin_password_path()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, f"{password}\n".encode("utf-8"))
    finally:
        os.close(fd)
    return path


def _log_generated_password_fallback(password: str, log_credentials: bool) -> None:
    """Emit a generated password only when it could not be stored safely."""
    if log_credentials:
        logger.warning("Initial admin password: %s", password)  # nosec - explicit fallback
    else:
        logger.warning(
            "The generated initial admin password could not be stored. Reset it with "
            "`python -m scripts.set_admin_password`."
        )


def bootstrap_admin(db: Session):
    """Create admin user on first run if no users exist."""
    if db.query(User).count() > 0:
        return

    username = os.getenv("ADMIN_USERNAME", "admin")
    configured_password = os.getenv("ADMIN_PASSWORD") or None
    generated_password = configured_password is None
    password = configured_password or secrets.token_urlsafe(20)
    # ADMIN_BOOTSTRAP_LOG only governs the fallback that prints a generated
    # password when it cannot be stored. A configured password and the path of
    # the credential file are never secrets, so they are always reported.
    log_credentials = os.getenv("ADMIN_BOOTSTRAP_LOG", "true").lower() != "false"

    admin = User(
        username=username,
        hashed_password=hash_password(password),
        role="admin",
        is_active=True,
        # Bootstrap creates a password-capable account only in local/mixed mode
        # (main.py never calls it for oidc-only). A configured password is the
        # operator's choice; a generated one must be replaced at the first
        # password login in multi-user mode. SSO-only accounts are provisioned
        # separately with a NULL password and this flag false.
        must_change_password=generated_password,
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)

    # init_db() runs before the first administrator exists, so its legacy settings
    # migration cannot import GEMINI_API_KEY on a brand-new installation. Seed the
    # key when the administrator is actually created; later startups keep the
    # stored user setting unchanged.
    gemini_api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_api_key:
        db.add(
            UserSetting(
                user_id=admin.id,
                key="gemini_api_key",
                value=gemini_api_key,
            )
        )
        db.commit()

    from sqlalchemy import text

    for table in ["collection", "wishlist", "binders", "product_purchases", "portfolio_snapshots"]:
        db.execute(text(f"UPDATE {table} SET user_id = :uid WHERE user_id IS NULL"), {"uid": admin.id})
    db.commit()

    if generated_password:
        password_path = _initial_admin_password_path()
        try:
            stored_path = _write_initial_admin_password(password)
        except FileExistsError:
            logger.warning(
                "Generated initial admin password was not stored: %s already exists "
                "and does not contain the password generated for this account; the "
                "file was left untouched.",
                password_path,
            )
            _log_generated_password_fallback(password, log_credentials)
        except OSError as exc:
            logger.warning(
                "Could not store the generated initial admin password at %s: %s",
                password_path,
                exc,
            )
            _log_generated_password_fallback(password, log_credentials)
        else:
            logger.warning(
                "Initial admin user %r created with a generated password. It is stored "
                "in %s (mode 0600); read it, keep it safe, then delete the file.",
                username,
                stored_path,
            )
    else:
        logger.info(
            "Initial admin user %r created with the password from ADMIN_PASSWORD.",
            username,
        )
