# le tabelle di portfolio: portafogli, posizioni, ordini applicati
from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Portfolio(Base):
    __tablename__ = "portfolios"
    __table_args__ = (CheckConstraint("cash_cents >= 0", name="ck_cash_not_negative"),)   # invariante 1

    email: Mapped[str] = mapped_column(primary_key=True)        # un portafoglio per utente
    initial_cash_cents: Mapped[int] = mapped_column(BigInteger)
    cash_cents: Mapped[int] = mapped_column(BigInteger)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Position(Base):
    __tablename__ = "positions"
    __table_args__ = (CheckConstraint("quantity >= 0", name="ck_quantity_not_negative"),)  # invariante 1

    email: Mapped[str] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(primary_key=True)
    quantity: Mapped[int] = mapped_column(BigInteger, default=0)  # azioni intere


class AppliedOrder(Base):
    """Uno per ordine: la PK su order_id è ciò che impedisce la doppia applicazione (invariante 2)."""
    __tablename__ = "applied_orders"

    order_id: Mapped[str] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(index=True)
    symbol: Mapped[str]
    side: Mapped[str]                                             # BUY o SELL
    quantity: Mapped[int] = mapped_column(BigInteger)
    price_cents: Mapped[int] = mapped_column(BigInteger)
    price_date: Mapped[str]
    status: Mapped[str]                                           # EXECUTED o REJECTED
    reason: Mapped[str] = mapped_column(default="")
    cash_after_cents: Mapped[int] = mapped_column(BigInteger)
    position_after: Mapped[int] = mapped_column(BigInteger)
    applied_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
