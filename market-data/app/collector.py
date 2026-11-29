# la raccolta giornaliera: per ogni simbolo seguito, le sedute mancanti fino all'ultima chiusa
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app import source
from app.config import COLLECT_AT, COLLECT_ON_STARTUP, HISTORY_DAYS, SERVICE_NAME
from app.db import SessionLocal
from app.logs import request_id
from app.market import NY, last_closed_session
from app.models import CollectionRun, Price, WatchlistItem
from app.store import save_bars

log = logging.getLogger(SERVICE_NAME)
_running = threading.Lock()                  # una raccolta alla volta (pianificata o manuale)


def is_running() -> bool:
    return _running.locked()


def collect(trigger: str) -> int | None:
    """Esegue una raccolta e ne restituisce l'id; None se un'altra è già in corso."""
    if not _running.acquire(blocking=False):
        log.info("collection already running, %s skipped", trigger)
        return None
    try:
        return _collect(trigger)
    finally:
        _running.release()


def _collect(trigger: str) -> int:
    until = last_closed_session()
    with SessionLocal() as session:
        run = CollectionRun(trigger=trigger, target_day=until)
        session.add(run)
        session.commit()
        run_id = run.id
        symbols = session.scalars(select(WatchlistItem.symbol).distinct()).all()
    token = request_id.set(f"collect-{run_id}")      # i log della raccolta hanno un loro id
    calls_before = source.calls_made
    ok = skipped = failed = 0
    errors: list[str] = []
    log.info("collection %d (%s): %d symbols, up to %s", run_id, trigger, len(symbols), until)
    try:
        for symbol in symbols:
            with SessionLocal() as session:
                last = session.scalar(select(func.max(Price.day)).where(Price.symbol == symbol))
            if last is not None and last >= until:  # già aggiornato: nessun credito speso
                skipped += 1
                continue
            # da last in poi (ON CONFLICT rende innocua la riga già presente); senza storico: gli ultimi N
            size = HISTORY_DAYS if last is None else max(HISTORY_DAYS, (until - last).days + 5)
            try:
                bars = source.daily_bars(symbol, start=last, outputsize=min(size, 5000))
                with SessionLocal() as session:
                    saved = save_bars(session, symbol, bars, until)
                log.info("%s: %d bars saved", symbol, saved)
                ok += 1
            except source.SourceError as error:   # un simbolo fallito non ferma gli altri
                log.warning("%s: %s", symbol, error)
                failed += 1
                errors.append(f"{symbol}: {error}")
    finally:
        status = "ok" if failed == 0 else ("failed" if ok == 0 and skipped == 0 else "partial")
        with SessionLocal() as session:
            run = session.get(CollectionRun, run_id)
            run.finished_at = datetime.now(timezone.utc)
            run.status, run.symbols_ok, run.symbols_skipped, run.symbols_failed = status, ok, skipped, failed
            run.calls = source.calls_made - calls_before
            run.detail = "; ".join(errors)[:1000]
            session.commit()
        log.info("collection %d %s: ok=%d skipped=%d failed=%d calls=%d",
                 run_id, status, ok, skipped, failed, source.calls_made - calls_before)
        request_id.reset(token)
    return run_id


def next_run(now: datetime) -> datetime:
    """Il prossimo giorno feriale alle COLLECT_AT di New York."""
    hour, minute = map(int, COLLECT_AT.split(":"))
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    while candidate.weekday() >= 5:
        candidate += timedelta(days=1)
    return candidate


def _loop() -> None:
    if COLLECT_ON_STARTUP:                     # dopo un fermo, recupera le sedute perse
        time.sleep(5)
        _safe_collect("startup")
    while True:
        target = next_run(datetime.now(NY))
        log.info("next collection at %s", target.isoformat())
        while (remaining := (target - datetime.now(NY)).total_seconds()) > 0:
            time.sleep(min(remaining, 3600))   # si risveglia almeno ogni ora: niente deriva
        _safe_collect("schedule")


def _safe_collect(trigger: str) -> None:
    try:
        collect(trigger)
    except Exception:                          # es. database giù: il ciclo continua, si riprova domani
        log.exception("collection %s crashed", trigger)


def start_scheduler() -> None:
    threading.Thread(target=_loop, name="collector", daemon=True).start()
