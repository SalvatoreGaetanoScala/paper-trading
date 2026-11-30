# i formati JSON di orders
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class OrderIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    symbol: str = Field(pattern=r"^[A-Za-z0-9.\-]{1,15}$")
    side: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0)                  # azioni intere


class OrderOut(BaseModel):
    id: str
    idempotency_key: str | None
    email: str
    symbol: str
    side: str
    quantity: int
    status: str
    reason: str
    price: float | None                          # in dollari, per leggerlo
    price_cents: int | None
    price_date: date | None                      # la data della chiusura usata
    cash_after: float | None
    position_after: int | None
    created_at: datetime
    updated_at: datetime
