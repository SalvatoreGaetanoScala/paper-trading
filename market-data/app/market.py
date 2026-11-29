# il calendario della borsa di New York: quale è l'ultima seduta già chiusa
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")        # gestisce da solo l'ora legale
CLOSE = time(16, 0)                      # NYSE: 9:30-16:00 di New York


def last_closed_session(now: datetime | None = None) -> date:
    """L'ultimo giorno feriale la cui seduta è terminata. Le festività non sono considerate."""
    now = (now or datetime.now(NY)).astimezone(NY)
    day = now.date()
    if now.time() < CLOSE:               # la seduta di oggi non è ancora chiusa
        day -= timedelta(days=1)
    while day.weekday() >= 5:            # sabato e domenica: nessuna seduta
        day -= timedelta(days=1)
    return day
