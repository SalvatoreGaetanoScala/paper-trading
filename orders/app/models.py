# la tabella degli ordini: uno per ordine, con l'esito e il prezzo usato
from datetime import date, datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_quantity_positive"),)

    id: Mapped[str] = mapped_column(primary_key=True)                     # uuid: è l'order_id inviato a portfolio
    idempotency_key: Mapped[str | None] = mapped_column(unique=True)      # UNIQUE: una chiave, un ordine
    email: Mapped[str] = mapped_column(index=True)
    symbol: Mapped[str]
    side: Mapped[str]                                                     # BUY o SELL
    quantity: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(default="PENDING")                # PENDING, EXECUTED, REJECTED
    reason: Mapped[str] = mapped_column(default="")
    price_cents: Mapped[int | None] = mapped_column(BigInteger)           # fissato una volta, poi non cambia
    price_date: Mapped[date | None]
    cash_after_cents: Mapped[int | None] = mapped_column(BigInteger)
    position_after: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
