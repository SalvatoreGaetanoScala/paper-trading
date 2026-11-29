# salvare i prezzi in modo idempotente: la stessa barra salvata due volte resta una riga
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Price


def save_bars(session: Session, symbol: str, bars: list[dict], until) -> int:
    # solo sedute chiuse: la barra di oggi, a borsa aperta, è parziale
    rows = [{"symbol": symbol, **bar} for bar in bars if bar["day"] <= until]
    if not rows:
        return 0
    stmt = insert(Price).values(rows)
    stmt = stmt.on_conflict_do_update(                      # INSERT ... ON CONFLICT (symbol, day) DO UPDATE
        index_elements=["symbol", "day"],
        set_={c: stmt.excluded[c] for c in ("open", "high", "low", "close", "volume")})
    session.execute(stmt)
    session.commit()
    return len(rows)
