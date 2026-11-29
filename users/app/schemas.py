# cosa entra ed esce dalle API
from datetime import datetime

from pydantic import BaseModel, Field


class UserIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class UserOut(BaseModel):
    email: str
    created_at: datetime
