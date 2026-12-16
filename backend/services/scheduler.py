from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.date import DateTrigger
import logging
import datetime

from services.sync_intervals import (
    DEFAULT_FULL_SYNC_INTERVAL_DAYS,
    DEFAULT_PRICE_SYNC_INTERVAL_MINUTES,
    parse_stored_sync_interval,
)

logger = logging.getLogger(__name__)
# Give the persistent scan queue a short recovery window without changing other jobs.
scheduler = BackgroundScheduler()
_SCAN_QUEUE_MISFIRE_GRACE_SECONDS = 60

_DEFAULT_FULL_SYNC_DAYS = DEFAULT_FULL_SYNC_INTERVAL_DAYS
_DEFAULT_PRICE_SYNC_MINUTES = DEFAULT_PRICE_SYNC_INTERVAL_MINUTES
_DEFAULT_ARTWORK_SWEEP_INTERVAL_HOURS = 6
_DEFAULT_ARTWORK_SWEEP_BATCH_SIZE = 40

# The first artwork sweep waits for startup work, then repeats on the configured
# interval. A late dispatch may still start within an hour.
ARTWORK_SWEEP_STARTUP_DELAY = datetime.timedelta(minutes=3)
ARTWORK_SWEEP_MISFIRE_GRACE_SECONDS = 60 * 60



def _get_sync_interval(key: str, *, unit: str, default: int, minimum: int) -> int:
    """Read a legacy-compatible cadence without rewriting persisted settings."""
    try:
        from database import SessionLocal
        from models import Setting
        with SessionLocal() as db:
            row = db.query(Setting).filter(Setting.key == key).first()
            if row is None:
                return default
            try:
                return parse_stored_sync_interval(row.value, unit=unit, minimum=minimum)
            except ValueError:
                logger.warning("Ignoring invalid stored %s; using %s %s", key, default, unit)
    except Exception:
        pass
    return default

# The first run after a process start is delayed slightly so startup work wins.
STARTUP_FULL_SYNC_DELAY = datetime.timedelta(minutes=1)
# A full sync takes ~20 minutes. Sleep/suspend and restarts must not turn an
# on-time run into a missed one, so a late dispatch may still start within an hour.
FULL_SYNC_MISFIRE_GRACE_SECONDS = 60 * 60
# Minimum age for cleanup candidates; execution-lock ownership is still required.
ORPHANED_FULL_SYNC_AFTER = datetime.timedelta(hours=6)
# A failed or blocked attempt is retried after this delay rather than a whole
# interval, without retrying in a tight loop.
FULL_SYNC_RETRY_DELAY = datetime.timedelta(hours=1)


def _get_full_sync_interval_days() -> int:
    return _get_sync_interval(
        "full_sync_interval_days", unit="days",
        default=_DEFAULT_FULL_SYNC_DAYS, minimum=1,
    )


def _get_price_sync_interval_minutes() -> int:
    return _get_sync_interval(
        "price_sync_interval_minutes", unit="minutes",
        default=_DEFAULT_PRICE_SYNC_MINUTES, minimum=30,
    )


def _get_artwork_sweep_interval_hours() -> int:
    """Read the artwork sweep interval from DB settings."""
    try:
        from database import SessionLocal
        from models import Setting
        from services.artwork_backfill import MAX_SWEEP_INTERVAL_HOURS
        with SessionLocal() as db:
            row = db.query(Setting).filter(Setting.key == "artwork_sweep_interval_hours").first()
            if row:
                value = int(row.value)
                if 1 <= value <= MAX_SWEEP_INTERVAL_HOURS:
                    return value
    except Exception:
        pass
    return _DEFAULT_ARTWORK_SWEEP_INTERVAL_HOURS


def _get_artwork_sweep_batch_size() -> int:
    """Read the per-sweep set limit from DB settings."""
    try:
        from database import SessionLocal
        from services.artwork_backfill import _batch_size
        with SessionLocal() as db:
            return _batch_size(db)
    except Exception:
        pass
    return _DEFAULT_ARTWORK_SWEEP_BATCH_SIZE


def run_full_sync() -> dict:
    """Full sync job — syncs sets + cards + prices.

    This intentionally does not check the cadence: the manual /api/sync endpoint
    shares ``perform_full_sync`` and must always bypass the scheduler guard
    (only the overlap guard in ``sync_service`` applies to both).
    """
    from database import SessionLocal
    from services.sync_service import perform_full_sync

    try:
        with SessionLocal() as db:
            logger.info("Starting scheduled full sync...")
            result = perform_full_sync(db)
            logger.info("Scheduled full sync finished with status=%s", result.get("status"))
            return result
    except Exception as e:
        logger.error(f"Scheduled full sync failed: {e}")
        return {"status": "error", "error": str(e)}


def _as_utc_naive(value: datetime.datetime) -> datetime.datetime:
    """Normalize a datetime (naive UTC or aware) to naive UTC for comparison."""
    if value.tzinfo is not None and value.utcoffset() is not None:
        return value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return value


def _as_utc(value: datetime.datetime) -> datetime.datetime:
    """Attach UTC to a naive UTC datetime for APScheduler."""
    if value.tzinfo is not None and value.utcoffset() is not None:
        return value.astimezone(datetime.timezone.utc)
    return value.replace(tzinfo=datetime.timezone.utc)


def _full_sync_log_filter():
    """Match full-sync rows, including legacy rows that predate ``sync_type``."""
    from sqlalchemy import or_
    from models import SyncLog

    return or_(SyncLog.sync_type == "full", SyncLog.sync_type.is_(None))


def last_successful_full_sync_finished_at(db) -> datetime.datetime | None:
    """Return when the last successful full sync finished, or None if unknown."""
    from models import SyncLog

    row = db.query(SyncLog.finished_at).filter(
        SyncLog.status == "success",
        _full_sync_log_filter(),
        SyncLog.finished_at.isnot(None),
    ).order_by(SyncLog.finished_at.desc()).first()
    return row[0] if row else None


def next_full_sync_run_time(
    now_utc: datetime.datetime,
    interval_days: int,
    last_success_finished_at: datetime.datetime | None = None,
) -> datetime.datetime:
    """Compute the startup next-run time from the last successful full sync.

    A process restart must not postpone a due sync: the due time is always
    derived from persistent sync_log history, not from process start. With no
    successful history (fresh install, restored database) the sync runs soon
    after startup, which is also the first-boot behaviour.
    """
    interval = datetime.timedelta(days=max(1, int(interval_days)))
    earliest = now_utc + STARTUP_FULL_SYNC_DELAY
    if last_success_finished_at is None:
        return earliest

    due_at = _as_utc_naive(last_success_finished_at) + interval
    if due_at <= _as_utc_naive(now_utc):
        return earliest
    return _as_utc(due_at)


def next_full_sync_attempt(
    now_utc: datetime.datetime,
    interval_days: int,
    last_success_finished_at: datetime.datetime | None = None,
    status: str = "success",
) -> datetime.datetime:
    """Next scheduled attempt after a run, computed from the run's outcome.

    An interval trigger fires at fixed offsets from its previous *scheduled*
    time, while the due check measures from when the last successful run
    *finished*. Left alone, that mismatch makes every second fire "not due" and
    halves the cadence, so the next run is re-armed explicitly after every
    attempt: the due time after a success, the same due time after an early
    fire, and a short retry after a failure or a blocked run.
    """
    interval = datetime.timedelta(days=max(1, int(interval_days)))
    if last_success_finished_at is not None:
        due_at = _as_utc_naive(last_success_finished_at) + interval
        if status in ("success", "not-due") and due_at > _as_utc_naive(now_utc):
            return _as_utc(due_at)
        if status == "success":
            return _as_utc(_as_utc_naive(now_utc) + interval)
    return now_utc + FULL_SYNC_RETRY_DELAY


def rearm_full_sync_after_attempt(status: str) -> None:
    """Move the scheduled full-sync job to the next outcome-derived time."""
    if not scheduler.running:
        return

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    interval_days = max(1, _get_full_sync_interval_days())
    last_success = None
    try:
        from database import SessionLocal
        with SessionLocal() as db:
            last_success = last_successful_full_sync_finished_at(db)
    except Exception:
        logger.warning(
            "Could not read the last successful full sync while re-arming",
            exc_info=True,
        )

    next_run_time = next_full_sync_attempt(
        now_utc, interval_days, last_success, status
    )
    try:
        scheduler.modify_job("full_sync_job", next_run_time=next_run_time)
        logger.info("Next scheduled full sync: %s", next_run_time.isoformat())
    except Exception:
        logger.warning("Could not re-arm the full sync job", exc_info=True)


def run_scheduled_full_sync() -> dict:
    """Scheduler-only wrapper that enforces the DB-backed full-sync cadence.

    APScheduler replaces the trigger's next run on every process start, so the
    cadence has to be re-derived from the last successful sync here rather than
    trusted from process uptime, and re-armed after the attempt so the interval
    trigger cannot drift against the finish-time due check. The manual admin
    endpoint calls ``perform_full_sync`` directly and keeps bypassing this guard.
    """
    from database import SessionLocal

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    interval_days = max(1, _get_full_sync_interval_days())
    try:
        with SessionLocal() as db:
            last_success = last_successful_full_sync_finished_at(db)
    except Exception:
        logger.warning(
            "Could not read the last successful full sync; retrying later",
            exc_info=True,
        )
        rearm_full_sync_after_attempt("error")
        return {"status": "error", "reason": "Full-sync history is temporarily unavailable"}

    last_success_naive = (
        _as_utc_naive(last_success) if last_success is not None else None
    )
    if last_success_naive is not None:
        due_at = last_success_naive + datetime.timedelta(days=interval_days)
        if due_at > _as_utc_naive(now_utc):
            reason = (
                f"last successful full sync finished at "
                f"{last_success_naive.strftime('%Y-%m-%dT%H:%M:%SZ')}; "
                f"next run not due before {due_at.strftime('%Y-%m-%dT%H:%M:%SZ')}"
            )
            logger.info("Scheduled full sync not due: %s", reason)
            result = {"status": "not-due", "reason": reason}
        else:
            result = run_full_sync()
    else:
        result = run_full_sync()

    rearm_full_sync_after_attempt(result.get("status", "error"))
    return result


def mark_orphaned_full_sync_rows_failed(db, stale_after: datetime.timedelta | None = None) -> int:
    """Fail old running rows only while owning the full-sync execution lock.

    Age is a candidate filter, not evidence that a worker stopped. PostgreSQL
    full syncs hold the same advisory lock across every commit, so cleanup must
    acquire it before reading rows and retain it through the cleanup commit.
    Other dialects have no equivalent cross-process proof: leave history alone.
    """
    from models import SyncLog
    from services.sync_service import _db_dialect_name, _full_sync_lock

    if _db_dialect_name(db) != "postgresql":
        logger.info("Skipping full-sync history cleanup: no cross-process execution lock")
        return 0

    with _full_sync_lock(db) as acquired:
        if not acquired:
            logger.info("Skipping full-sync history cleanup: a full sync owns the execution lock")
            return 0

        stale_after = stale_after or ORPHANED_FULL_SYNC_AFTER
        now = datetime.datetime.utcnow()
        cutoff = now - stale_after
        rows = db.query(SyncLog).filter(
            SyncLog.status == "running",
            _full_sync_log_filter(),
            (SyncLog.started_at.is_(None)) | (SyncLog.started_at < cutoff),
        ).all()
        if not rows:
            return 0

        note = "No active full-sync lock owner; the previous run did not finish."
        for row in rows:
            row.status = "error"
            row.finished_at = now
            row.error_message = f"{row.error_message}\n{note}" if row.error_message else note
        db.commit()
        logger.warning(
            "Marked %s orphaned full sync row(s) as failed: %s",
            len(rows),
            ", ".join(str(row.id) for row in rows),
        )
        return len(rows)


def run_price_sync():
    """Price-only sync job."""
    from database import SessionLocal
    from services.sync_service import perform_price_sync

    db = SessionLocal()
    try:
        logger.info("Starting scheduled price sync...")
        perform_price_sync(db)
        logger.info("Scheduled price sync completed successfully")
    except Exception as e:
        logger.error(f"Scheduled price sync failed: {e}")
    finally:
        db.close()


def run_artwork_sweep_job() -> dict:
    """Backfill card artwork TCGdex published after a card was first synced.

    ``services.artwork_backfill`` is imported inside the job body on purpose:
    the scheduler must stay importable even if that module is unavailable.
    """
    try:
        from services.artwork_backfill import run_artwork_sweep
    except Exception as exc:
        logger.warning("Artwork sweep unavailable: %s", exc)
        return {"status": "skipped", "reason": str(exc)}

    limit = _get_artwork_sweep_batch_size()
    try:
        result = run_artwork_sweep(limit=limit)
        logger.info(
            "Artwork sweep complete: sets_checked=%s cards_updated=%s sets_failed=%s remaining=%s (limit=%s)",
            result.get("sets_checked"),
            result.get("cards_updated"),
            result.get("sets_failed"),
            result.get("remaining"),
            limit,
        )
        return result
    except Exception as exc:
        logger.exception("Artwork sweep failed")
        return {"status": "error", "error": str(exc)}


def run_scan_queue_maintenance():
    """Recover, process, and expire persistent background scans."""
    import asyncio

    from database import SessionLocal
    from services.gemini_rate_limit import purge_stale_quota_states
    from services.provider_rate_limit import purge_stale_provider_limit_states
    from services.scan_queue import (
        drain_scan_queue,
        purge_expired_scan_jobs,
        recover_expired_leases,
    )
    from services.scan_storage import purge_orphaned_scan_directories

    db = SessionLocal()
    try:
        recovered = recover_expired_leases(db)
        removed = purge_expired_scan_jobs(db)
        orphans = purge_orphaned_scan_directories(db)
        stale_quotas = purge_stale_quota_states()
        stale_provider_limits = purge_stale_provider_limit_states()
        if recovered or removed or orphans or stale_quotas or stale_provider_limits:
            logger.info(
                "Scan queue maintenance recovered %s lease(s), expired %s job(s), "
                "removed %s orphaned upload directory/directories, and purged %s "
                "inactive Gemini quota state(s) and %s provider limit state(s)",
                recovered,
                removed,
                orphans,
                stale_quotas,
                stale_provider_limits,
            )
    except Exception:
        db.rollback()
        logger.exception("Scan queue recovery/expiry failed")
    finally:
        db.close()

    try:
        asyncio.run(drain_scan_queue(max_items=50))
    except Exception:
        logger.exception("Scan queue processing failed")


def run_idempotency_cleanup():
    """Delete expired Idempotency-Key rows."""
    from database import SessionLocal
    from services.idempotency import purge_expired_idempotency_keys

    db = SessionLocal()
    try:
        removed = purge_expired_idempotency_keys(db)
        if removed:
            logger.info("Idempotency cleanup removed %s expired key(s)", removed)
    except Exception:
        db.rollback()
        logger.exception("Idempotency key cleanup failed")
    finally:
        db.close()


def run_pokedex_metadata_backfill():
    """One-time startup backfill for Pokédex mappings added to existing card rows."""
    from database import SessionLocal
    from services.pokedex_backfill import run_pokedex_metadata_backfill as run_backfill
    from services.pokedex_backfill import startup_pokedex_backfill_batch_delay_seconds
    from services.pokedex_backfill import startup_pokedex_backfill_batch_limit

    db = SessionLocal()
    try:
        logger.info("Starting one-time Pokédex metadata backfill...")
        result = run_backfill(
            db,
            batch_limit=startup_pokedex_backfill_batch_limit(),
            batch_delay_seconds=startup_pokedex_backfill_batch_delay_seconds(),
        )
        if result.get("skipped"):
            logger.info("Pokédex metadata backfill skipped: %s", result.get("reason"))
        elif result.get("completed"):
            logger.info(
                "Pokédex metadata backfill completed: attempted=%s updated=%s missing=%s failed=%s batches=%s",
                result["attempted"],
                result["updated"],
                result["missing"],
                result["failed"],
                result["batches"],
            )
        else:
            logger.warning(
                "Pokédex metadata backfill stopped before completion: attempted=%s updated=%s missing=%s failed=%s batches=%s",
                result["attempted"],
                result["updated"],
                result["missing"],
                result["failed"],
                result["batches"],
            )
    except Exception as e:
        logger.error("Pokédex metadata backfill failed: %s", e)
    finally:
        db.close()


# Keep legacy alias
def run_sync():
    """Legacy alias for run_full_sync."""
    run_full_sync()


def start_scheduler():
    """Start the background scheduler with separate full and small price sync jobs."""
    if not scheduler.running:
        now_utc = datetime.datetime.now(datetime.timezone.utc)

        from database import SessionLocal
        from services.pokedex_backfill import (
            missing_pokedex_metadata_count,
            pokedex_metadata_backfill_completed,
            startup_pokedex_backfill_enabled,
        )
        with SessionLocal() as db:
            try:
                mark_orphaned_full_sync_rows_failed(db)
            except Exception:
                logger.warning("Could not clear orphaned full sync rows", exc_info=True)
                try:
                    db.rollback()
                except Exception:
                    pass
            needs_pokedex_backfill = (
                startup_pokedex_backfill_enabled()
                and not pokedex_metadata_backfill_completed(db)
                and missing_pokedex_metadata_count(db) > 0
            )
            try:
                last_full_sync_success = last_successful_full_sync_finished_at(db)
            except Exception:
                logger.warning(
                    "Could not read the last successful full sync; scheduling from startup",
                    exc_info=True,
                )
                last_full_sync_success = None

        full_interval_days = max(1, _get_full_sync_interval_days())
        price_interval_minutes = _get_price_sync_interval_minutes()
        artwork_interval_hours = max(1, _get_artwork_sweep_interval_hours())

        # Job 1: Full sync (sets + cards + tracked prices). The cadence is
        # derived from the last successful run in sync_log so restarts cannot
        # postpone it indefinitely.
        full_next_run = next_full_sync_run_time(
            now_utc,
            full_interval_days,
            last_full_sync_success,
        )
        scheduler.add_job(
            run_scheduled_full_sync,
            trigger=IntervalTrigger(days=full_interval_days),
            id="full_sync_job",
            name="Pokemon TCG Full Sync",
            replace_existing=True,
            next_run_time=full_next_run,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=FULL_SYNC_MISFIRE_GRACE_SECONDS,
        )

        # Recurring auto sync: small price sync.
        scheduler.add_job(
            run_price_sync,
            trigger=IntervalTrigger(minutes=price_interval_minutes),
            id="price_sync_job",
            name="Pokemon TCG Price Sync",
            replace_existing=True,
            next_run_time=now_utc + datetime.timedelta(minutes=price_interval_minutes),
        )

        # Artwork sweep: recover artwork TCGdex publishes after a card was
        # synced. The job imports services.artwork_backfill lazily.
        scheduler.add_job(
            run_artwork_sweep_job,
            trigger=IntervalTrigger(hours=artwork_interval_hours),
            id="artwork_sweep_job",
            name="Card Artwork Sweep",
            replace_existing=True,
            next_run_time=now_utc + ARTWORK_SWEEP_STARTUP_DELAY,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=ARTWORK_SWEEP_MISFIRE_GRACE_SECONDS,
        )

        scheduler.add_job(
            run_scan_queue_maintenance,
            trigger=IntervalTrigger(minutes=1),
            id="scan_queue_maintenance_job",
            name="Persistent Scan Queue",
            replace_existing=True,
            next_run_time=now_utc + datetime.timedelta(seconds=45),
            misfire_grace_time=_SCAN_QUEUE_MISFIRE_GRACE_SECONDS,
            coalesce=True,
        )

        scheduler.add_job(
            run_idempotency_cleanup,
            trigger=IntervalTrigger(hours=1),
            id="idempotency_key_cleanup_job",
            name="Idempotency Key Cleanup",
            replace_existing=True,
            next_run_time=now_utc + datetime.timedelta(minutes=5),
        )

        if needs_pokedex_backfill:
            scheduler.add_job(
                run_pokedex_metadata_backfill,
                trigger=DateTrigger(run_date=now_utc + datetime.timedelta(seconds=30)),
                id="pokedex_metadata_backfill_job",
                name="One-time Pokédex Metadata Backfill",
                replace_existing=True,
            )

        scheduler.start()
        logger.info(
            f"Scheduler started — full sync every {full_interval_days} days "
            f"(next run {full_next_run.isoformat()}), "
            f"small price sync every {price_interval_minutes} minutes, "
            f"artwork sweep every {artwork_interval_hours} hours"
            f"{', one-time Pokédex metadata backfill scheduled' if needs_pokedex_backfill else ''}"
        )
    else:
        logger.info("Scheduler already running")


def stop_scheduler():
    """Stop the background scheduler."""
    if scheduler.running:
        scheduler.shutdown()
        logger.info("Scheduler stopped")


def reschedule_full_sync(interval_days: int):
    """Reschedule the full sync job with a new interval.

    The next run stays anchored to the last successful full sync, so applying a
    shorter interval to an overdue install starts a sync soon instead of waiting
    a full new interval from now.
    """
    if scheduler.running:
        next_run_time = None
        try:
            from database import SessionLocal
            with SessionLocal() as db:
                next_run_time = next_full_sync_run_time(
                    datetime.datetime.now(datetime.timezone.utc),
                    interval_days,
                    last_successful_full_sync_finished_at(db),
                )
        except Exception:
            logger.warning(
                "Could not read the last successful full sync; rescheduling from now",
                exc_info=True,
            )
        scheduler.reschedule_job(
            "full_sync_job",
            trigger=IntervalTrigger(days=interval_days),
        )
        if next_run_time is not None:
            # reschedule_job anchors the next run to now; restore the
            # cadence-derived time instead of a full new interval from now.
            scheduler.modify_job("full_sync_job", next_run_time=next_run_time)
        logger.info(f"Full sync rescheduled to every {interval_days} days")


def reschedule_price_sync(interval_minutes: int):
    """Reschedule the price sync job with a new interval."""
    if scheduler.running:
        scheduler.reschedule_job(
            "price_sync_job",
            trigger=IntervalTrigger(minutes=interval_minutes),
        )
        logger.info(f"Price sync rescheduled to every {interval_minutes} minutes")
