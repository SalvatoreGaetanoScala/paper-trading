# cosa entra ed esce dalle API di market-data
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict


class WatchIn(BaseModel):
    symbol: str


class WatchOut(BaseModel):
    email: str
    symbol: str
    history_loaded: bool             # False: la fonte non ha risposto, lo storico arriva alla prossima raccolta


class WatchlistOut(BaseModel):
    email: str
    symbols: list[str]


class LatestOut(BaseModel):
    symbol: str
    date: date                       # la data della chiusura: il client vede quanto è vecchio il prezzo
    close: float
    expected_date: date              # l'ultima seduta chiusa
    stale: bool                      # True: manca almeno una seduta (raccolta fallita o saltata)


class AverageOut(BaseModel):
    symbol: str
    days: int                        # N richiesto
    count: int                       # sedute effettivamente usate
    average_close: float
    from_date: date
    to_date: date


class BarOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: int


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    trigger: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    target_day: date | None
    symbols_ok: int
    symbols_skipped: int
    symbols_failed: int
    calls: int
    detail: str
