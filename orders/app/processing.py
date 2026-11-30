# porta un ordine da PENDING a EXECUTED o REJECTED; si può richiamare quante volte si vuole
import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, update

from app.clients import Unavailable, latest_price, user_exists
from app.config import RECOVER_AFTER, RECOVER_EVERY, SERVICE_NAME
from app.db import SessionLocal
from app.logs import request_id
from app.models import Order
from app import portfolio_client

log = logging.getLogger(SERVICE_NAME)


def _finish(order_id: str, status: str, reason: str = "", **values) -> None:
    # WHERE status = 'PENDING': il primo che chiude l'ordine vince, l'esito non viene più riscritto
    with SessionLocal() as session:
        session.execute(update(Order).where(Order.id == order_id, Order.status == "PENDING")
                        .values(status=status, reason=reason, **values))
        session.commit()
    log.info("order %s: %s %s", order_id, status, reason)


def _fix_price(order_id: str, cents: int, day: date) -> tuple[int, date]:
    # il prezzo si fissa una sola volta: se una ripresa concorrente l'ha già fissato, vale il suo
    with SessionLocal() as session:
        session.execute(update(Order).where(Order.id == order_id, Order.price_cents.is_(None))
                        .values(price_cents=cents, price_date=day))
        session.commit()
        order = session.get(Order, order_id)
        return order.price_cents, order.price_date


def process(order_id: str) -> None:
    """Solleva Unavailable se un servizio non risponde: l'ordine resta PENDING e si potrà riprendere."""
    with SessionLocal() as session:
        order = session.get(Order, order_id)
        if order is None or order.status != "PENDING":
            return
        email, symbol, side, quantity = order.email, order.symbol, order.side, order.quantity
        price_cents, price_date = order.price_cents, order.price_date
    # la sessione è chiusa: nessuna connessione al database resta occupata durante le chiamate remote

    if price_cents is None:
        if not user_exists(email):                        # utente mai esistito o cancellato
            _finish(order_id, "REJECTED", "user not found")
            return
        price = latest_price(symbol)
        if price is None:
            _finish(order_id, "REJECTED", "no price for symbol")
            return
        price_cents, price_date = _fix_price(order_id, *price)

    try:
        reply = portfolio_client.apply_order(order_id, email, symbol, side, quantity, price_cents, price_date)
    except portfolio_client.InvalidOrder as error:
        _finish(order_id, "REJECTED", f"invalid order: {error}")
        return
    if reply.duplicate:
        log.info("order %s was already applied by portfolio: reusing its outcome", order_id)
    _finish(order_id, portfolio_client.status_name(reply), reply.reason,
            cash_after_cents=reply.cash_cents, position_after=reply.position)


def _recover_once() -> None:
    limit = datetime.now(timezone.utc) - timedelta(seconds=RECOVER_AFTER)
    with SessionLocal() as session:
        ids = session.scalars(select(Order.id).where(Order.status == "PENDING", Order.created_at < limit)
                              .order_by(Order.created_at).limit(50)).all()
    for order_id in ids:
        token = request_id.set(f"recover-{order_id[:8]}")
        try:
            log.info("resuming pending order %s", order_id)
            process(order_id)
        except Unavailable as error:
            log.warning("cannot resume yet: %s", error)    # riproverà al giro successivo
            return
        finally:
            request_id.reset(token)


def _loop() -> None:
    while True:
        time.sleep(RECOVER_EVERY)
        try:
            _recover_once()
        except Exception:                                  # il thread non deve morire
            log.exception("recovery round failed")


def start_recovery() -> None:
    threading.Thread(target=_loop, name="recovery", daemon=True).start()
