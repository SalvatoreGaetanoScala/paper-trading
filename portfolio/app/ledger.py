# la logica di business: applicare un ordine una sola volta, senza saldi negativi, anche in concorrenza
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import SERVICE_NAME
from app.db import SessionLocal
from app.models import AppliedOrder, Portfolio, Position

log = logging.getLogger(SERVICE_NAME)


class InvalidOrder(ValueError):
    """Ordine malformato (quantità o prezzo non positivi, lato sconosciuto): non viene registrato."""


@dataclass
class Outcome:
    status: str          # EXECUTED o REJECTED
    reason: str
    cash_cents: int
    position: int
    duplicate: bool


def _outcome(row: AppliedOrder, duplicate: bool) -> Outcome:
    return Outcome(row.status, row.reason, row.cash_after_cents, row.position_after, duplicate)


def apply_order(order_id: str, email: str, symbol: str, side: str,
                quantity: int, price_cents: int, price_date: str) -> Outcome:
    if not order_id:
        raise InvalidOrder("order_id is required")
    if side not in ("BUY", "SELL"):
        raise InvalidOrder("side must be BUY or SELL")
    if quantity <= 0 or price_cents <= 0:
        raise InvalidOrder("quantity and price must be positive")
    email, symbol = email.lower(), symbol.upper()

    with SessionLocal() as session:
        try:
            with session.begin():                                  # una transazione: tutto o niente
                done = session.get(AppliedOrder, order_id)
                if done is not None:                               # ordine già visto: la risposta salvata
                    return _outcome(done, duplicate=True)

                # SELECT ... FOR UPDATE: blocca la riga del portafoglio fino al commit.
                # Gli ordini dello stesso utente passano uno alla volta (utenti diversi restano in parallelo).
                portfolio = session.scalars(select(Portfolio).where(Portfolio.email == email)
                                            .with_for_update()).first()

                # ricontrollo dopo il lock: lo stesso ordine può essere stato applicato mentre aspettavamo
                done = session.get(AppliedOrder, order_id, populate_existing=True)
                if done is not None:
                    return _outcome(done, duplicate=True)

                position = session.get(Position, (email, symbol))
                held = position.quantity if position else 0
                cost = quantity * price_cents
                status, reason = "EXECUTED", ""

                if portfolio is None:
                    status, reason = "REJECTED", "no portfolio"
                elif side == "BUY" and portfolio.cash_cents < cost:
                    status, reason = "REJECTED", "insufficient cash"
                elif side == "SELL" and held < quantity:
                    status, reason = "REJECTED", "insufficient quantity"
                elif side == "BUY":                                # toglie dal cash, aggiunge alla posizione
                    portfolio.cash_cents -= cost
                    if position is None:
                        position = Position(email=email, symbol=symbol, quantity=0)
                        session.add(position)
                    position.quantity += quantity
                else:                                              # SELL: il contrario
                    position.quantity -= quantity
                    portfolio.cash_cents += cost

                row = AppliedOrder(order_id=order_id, email=email, symbol=symbol, side=side,
                                   quantity=quantity, price_cents=price_cents, price_date=price_date,
                                   status=status, reason=reason,
                                   cash_after_cents=portfolio.cash_cents if portfolio else 0,
                                   position_after=position.quantity if position else 0)
                session.add(row)                                   # l'esito, nella stessa transazione
            log.info("order %s %s %d %s @%d: %s %s", order_id, side, quantity, symbol,
                     price_cents, status, reason)
            return _outcome(row, duplicate=False)
        except IntegrityError:
            # due ApplyOrder con lo stesso order_id insieme (es. senza portafoglio, quindi senza lock):
            # la PK di applied_orders ne accetta uno solo; l'altro legge l'esito del primo
            session.rollback()
            done = session.get(AppliedOrder, order_id)
            if done is None:
                raise
            return _outcome(done, duplicate=True)
