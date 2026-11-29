# cosa entra ed esce dalle API REST di portfolio
from datetime import datetime

from pydantic import BaseModel


class OpenIn(BaseModel):
    email: str


class PositionOut(BaseModel):
    symbol: str
    quantity: int


class PortfolioOut(BaseModel):
    email: str
    initial_cash: float           # in USD, per chi legge
    cash: float
    cash_cents: int               # il valore esatto
    opened_at: datetime
    positions: list[PositionOut]


class CheckOut(BaseModel):
    email: str
    cash_cents: int
    expected_cash_cents: int      # iniziale - acquisti eseguiti + vendite eseguite
    cash_ok: bool                 # invariante 3
    positions_ok: bool            # ogni posizione = acquisti - vendite di quel simbolo
    non_negative_ok: bool         # invariante 1
    executed_orders: int
    rejected_orders: int
