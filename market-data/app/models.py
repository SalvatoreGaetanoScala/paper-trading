# le tabelle di market-data: watchlist, prezzi giornalieri (OHLCV), storico delle raccolte
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, DateTime, Numeric, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class WatchlistItem(Base):
    __tablename__ = "watchlist"

    email: Mapped[str] = mapped_column(primary_key=True)     # niente ForeignKey: gli utenti stanno nel DB di users
    symbol: Mapped[str] = mapped_column(primary_key=True)    # PK (email, symbol): un simbolo una volta per utente
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Price(Base):
    __tablename__ = "prices"

    symbol: Mapped[str] = mapped_column(primary_key=True)    # PK (symbol, day): una riga per simbolo e giornata
    day: Mapped[date] = mapped_column(primary_key=True)
    open: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    high: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    low: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    close: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    volume: Mapped[int] = mapped_column(BigInteger)


class CollectionRun(Base):
    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str]                                     # startup, schedule o manual
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    status: Mapped[str] = mapped_column(default="running")  # running, ok, partial, failed
    target_day: Mapped[date | None] = mapped_column(default=None)  # l'ultima seduta chiusa attesa
    symbols_ok: Mapped[int] = mapped_column(default=0)
    symbols_skipped: Mapped[int] = mapped_column(default=0)  # già aggiornati: nessuna chiamata
    symbols_failed: Mapped[int] = mapped_column(default=0)
    calls: Mapped[int] = mapped_column(default=0)            # chiamate alla fonte (crediti usati)
    detail: Mapped[str] = mapped_column(default="")
