from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from api.auth import get_current_user
from sqlalchemy.orm import Session
from database import get_db
from models import SyncLog, User
from services.sync_service import perform_sync, perform_price_sync
from services.sync_intervals import (
    DEFAULT_FULL_SYNC_INTERVAL_DAYS,
    parse_full_sync_interval_days,
    parse_price_sync_interval_minutes,
    price_sync_interval_options,
)
import datetime
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

_sync_running = False
_price_sync_running = False


def _ensure_utc_z(dt) -> str:
    """Convert a datetime to ISO string with Z suffix (UTC marker)."""
    if dt is None:
        return None
    # If naive (no tzinfo), treat as UTC
    if dt.tzinfo is None:
        return dt.strftime('%Y-%m-%dT%H:%M:%SZ')
    # If aware, convert to UTC
    utc_dt = dt.astimezone(datetime.timezone.utc)
    return utc_dt.strftime('%Y-%m-%dT%H:%M:%SZ')


def _sync_log_payload(sync_log: SyncLog | None):
    if not sync_log:
        return None
    return {
        "status": sync_log.status,
        "started_at": _ensure_utc_z(sync_log.started_at),
        "finished_at": _ensure_utc_z(sync_log.finished_at),
        "cards_updated": sync_log.cards_updated,
        "sets_updated": sync_log.sets_updated,
        "sync_type": sync_log.sync_type,
        "error_message": sync_log.error_message,
    }


@router.post("/")
def trigger_sync(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Manually trigger a full sync. Admin only."""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    global _sync_running
    if _sync_running:
        return {"message": "Sync already running", "status": "running"}

    def run_sync():
        global _sync_running
        _sync_running = True
        from database import SessionLocal
        sync_db = SessionLocal()
        try:
            perform_sync(sync_db)
        except Exception:
            logger.exception("Background full sync failed")
        finally:
            _sync_running = False
            sync_db.close()

    background_tasks.add_task(run_sync)
    return {"message": "Sync started", "status": "started"}


@router.post("/prices")
def trigger_price_sync(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    """Trigger a price-only sync."""
    global _price_sync_running
    if _price_sync_running:
        return {"message": "Price sync already running", "status": "running"}

    def run_price_sync():
        global _price_sync_running
        _price_sync_running = True
        from database import SessionLocal
        sync_db = SessionLocal()
        try:
            perform_price_sync(sync_db)
        except Exception:
            logger.exception("Background price sync failed")
        finally:
            _price_sync_running = False
            sync_db.close()

    background_tasks.add_task(run_price_sync)
    return {"message": "Price sync started", "status": "started"}


@router.post("/prices/all")
def trigger_all_price_sync(
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    """Trigger a forced price sync for all tracked cards."""
    global _price_sync_running
    if _price_sync_running:
        return {"message": "Price sync already running", "status": "running"}

    def run_all_price_sync():
        global _price_sync_running
        _price_sync_running = True
        from database import SessionLocal
        sync_db = SessionLocal()
        try:
            perform_price_sync(sync_db, force=True)
        except Exception:
            logger.exception("Background forced price sync failed")
        finally:
            _price_sync_running = False
            sync_db.close()

    background_tasks.add_task(run_all_price_sync)
    return {"message": "Full price sync started", "status": "started"}


@router.post("/reschedule-full")
def reschedule_full_sync(
    body: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reschedule the full sync job. Body: {"interval_days": <allowed days>}"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    from models import Setting
    from services.scheduler import reschedule_full_sync as _reschedule_full

    try:
        interval_days = parse_full_sync_interval_days(
            body.get("interval_days", DEFAULT_FULL_SYNC_INTERVAL_DAYS)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    row = db.query(Setting).filter(Setting.key == "full_sync_interval_days").first()
    if row:
        row.value = str(interval_days)
    else:
        db.add(Setting(key="full_sync_interval_days", value=str(interval_days)))
    db.commit()
    try:
        _reschedule_full(interval_days)
    except Exception:
        pass  # Scheduler may not be running in all contexts
    return {"message": f"Full sync rescheduled to every {interval_days} days"}


@router.post("/reschedule-prices")
def reschedule_price_sync(
    body: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Reschedule the price sync job. Body: {"interval_minutes": <allowed minutes>}"""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    from models import Setting
    from services.scheduler import reschedule_price_sync as _reschedule_price

    if "interval_minutes" not in body:
        raise HTTPException(
            status_code=422,
            detail=(
                "interval_minutes is required and must be one of "
                f"{price_sync_interval_options()} minutes"
            ),
        )
    try:
        interval_minutes = parse_price_sync_interval_minutes(
            body["interval_minutes"]
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Save setting
    row = db.query(Setting).filter(Setting.key == "price_sync_interval_minutes").first()
    if row:
        row.value = str(interval_minutes)
    else:
        db.add(Setting(key="price_sync_interval_minutes", value=str(interval_minutes)))
    db.commit()
    # Reschedule
    try:
        _reschedule_price(interval_minutes)
    except Exception:
        pass  # Scheduler may not be running in all contexts
    return {"message": f"Price sync rescheduled to every {interval_minutes} minutes"}


@router.get("/status")
def get_sync_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get sync status and history."""
    global _sync_running, _price_sync_running

    last_sync = db.query(SyncLog).order_by(SyncLog.started_at.desc()).first()
    last_full_sync = db.query(SyncLog).filter(SyncLog.sync_type == "full").order_by(SyncLog.started_at.desc()).first()
    last_price_sync = db.query(SyncLog).filter(SyncLog.sync_type == "price").order_by(SyncLog.started_at.desc()).first()
    recent_syncs = db.query(SyncLog).order_by(SyncLog.started_at.desc()).limit(10).all()

    history = [
        {
            "id": s.id,
            "started_at": _ensure_utc_z(s.started_at),
            "finished_at": _ensure_utc_z(s.finished_at),
            "cards_updated": s.cards_updated,
            "sets_updated": s.sets_updated,
            "status": s.status,
            "error_message": s.error_message,
            "sync_type": s.sync_type,
        }
        for s in recent_syncs
    ]

    return {
        "is_running": _sync_running,
        "is_price_sync_running": _price_sync_running,
        "last_sync": _sync_log_payload(last_sync),
        "last_full_sync": _sync_log_payload(last_full_sync),
        "last_price_sync": _sync_log_payload(last_price_sync),
        "history": history,
    }


@router.get("/artwork-status")
def get_artwork_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Artwork sweep status: artwork gaps, due sets and last run. Admin only."""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    from services.artwork_backfill import artwork_status

    return artwork_status(db)


@router.post("/artwork-recheck")
def trigger_artwork_recheck(
    background_tasks: BackgroundTasks,
    body: dict | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Recheck set artwork now. Body: {"setIds": [...], "limit": 40}. Admin only."""
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    from services.artwork_backfill import reserve_artwork_sweep, run_artwork_sweep

    body = body or {}
    set_ids = body.get("setIds")
    if set_ids is not None and (
        not isinstance(set_ids, list) or len(set_ids) > 40
        or any(not isinstance(sid, str) or not sid.strip() or len(sid) > 200 for sid in set_ids)
    ):
        raise HTTPException(status_code=422, detail="setIds must be a list of up to 40 nonempty string IDs (200 characters each)")
    set_ids = set_ids or None
    limit = body.get("limit")
    if limit is not None and (type(limit) is not int or not 1 <= limit <= 40):
        raise HTTPException(status_code=422, detail="limit must be an integer between 1 and 40")

    run_id = reserve_artwork_sweep()
    if run_id is None:
        return {"started": False, "reason": "Artwork sweep already running"}

    def run_sweep():
        try:
            run_artwork_sweep(limit=limit, set_ids=set_ids, force=True, _run_id=run_id)
        except Exception:
            logger.exception("Background artwork sweep failed")

    background_tasks.add_task(run_sweep)
    return {"started": True, "status": "queued", "runId": run_id}
