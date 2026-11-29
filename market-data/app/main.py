# gli endpoint di market-data
import re
import threading
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app import collector, source
from app.db import Base, engine, get_session
from app.logs import add_request_id_middleware, setup_logging
from app.market import last_closed_session
from app.models import CollectionRun, Price, WatchlistItem
from app.schemas import AverageOut, BarOut, LatestOut, RunOut, WatchIn, WatchlistOut, WatchOut
from app.store import save_bars
from app.users_client import user_exists

Base.metadata.create_all(engine)
log = setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    collector.start_scheduler()               # la raccolta giornaliera parte con il servizio
    yield


app = FastAPI(title="market-data", lifespan=lifespan)
add_request_id_middleware(app, log)

SYMBOL = re.compile(r"^[A-Z0-9.\-]{1,12}$")


def normalize(symbol: str) -> str:
    symbol = symbol.strip().upper()
    if not SYMBOL.match(symbol):
        raise HTTPException(status_code=422, detail="invalid symbol")
    return symbol


@app.get("/health")
def health():
    return {"status": "ok"}


# ---------- watchlist ----------

@app.post("/watchlist/{email}", response_model=WatchOut, status_code=201)
def follow(email: str, data: WatchIn, response: Response, session: Session = Depends(get_session)):
    email, symbol = email.lower(), normalize(data.symbol)
    if not user_exists(email):                                # chiamata a users, prima di usare il DB
        raise HTTPException(status_code=404, detail="user not found")
    already = session.get(WatchlistItem, (email, symbol)) is not None
    has_prices = session.scalar(select(func.count()).select_from(Price).where(Price.symbol == symbol)) > 0
    session.close()                                           # nessuna connessione aperta durante la chiamata esterna

    history_loaded = has_prices
    if not has_prices:                                        # simbolo nuovo per la piattaforma: lo storico
        try:
            bars = source.daily_bars(symbol)
            save_bars(session, symbol, bars, last_closed_session())
            history_loaded = True
        except source.UnknownSymbol:
            raise HTTPException(status_code=404, detail="unknown symbol")
        except source.SourceError as error:                   # fonte giù: si segue lo stesso, lo storico arriverà
            log.warning("history of %s not loaded: %s", symbol, error)

    if already:
        response.status_code = 200                            # richiesta ripetuta: stesso stato
    else:                                                     # due richieste concorrenti: vince la PK
        session.execute(insert(WatchlistItem).values(email=email, symbol=symbol).on_conflict_do_nothing())
        session.commit()
        log.info("%s follows %s", email, symbol)
    return WatchOut(email=email, symbol=symbol, history_loaded=history_loaded)


@app.get("/watchlist/{email}", response_model=WatchlistOut)
def watchlist(email: str, session: Session = Depends(get_session)):
    symbols = session.scalars(select(WatchlistItem.symbol).where(WatchlistItem.email == email.lower())
                              .order_by(WatchlistItem.symbol)).all()
    return WatchlistOut(email=email.lower(), symbols=list(symbols))


@app.delete("/watchlist/{email}/{symbol}", status_code=204)
def unfollow(email: str, symbol: str, session: Session = Depends(get_session)):
    # idempotente: smettere di seguire due volte lascia lo stesso stato; i prezzi restano
    session.execute(delete(WatchlistItem).where(WatchlistItem.email == email.lower(),
                                                WatchlistItem.symbol == normalize(symbol)))
    session.commit()


# ---------- prezzi ----------

@app.get("/prices/{symbol}/latest", response_model=LatestOut)
def latest(symbol: str, session: Session = Depends(get_session)):
    symbol = normalize(symbol)
    row = session.scalars(select(Price).where(Price.symbol == symbol)
                          .order_by(Price.day.desc()).limit(1)).first()
    if row is None:
        raise HTTPException(status_code=404, detail="no price for symbol")
    expected = last_closed_session()
    return LatestOut(symbol=symbol, date=row.day, close=float(row.close),
                     expected_date=expected, stale=row.day < expected)


@app.get("/prices/{symbol}/average", response_model=AverageOut)
def average(symbol: str, days: int = Query(default=30, ge=1, le=365), session: Session = Depends(get_session)):
    symbol = normalize(symbol)
    last_n = (select(Price.day, Price.close).where(Price.symbol == symbol)
              .order_by(Price.day.desc()).limit(days).subquery())   # le ultime N sedute salvate
    avg, count, first, last = session.execute(
        select(func.avg(last_n.c.close), func.count(), func.min(last_n.c.day), func.max(last_n.c.day))).one()
    if count == 0:
        raise HTTPException(status_code=404, detail="no price for symbol")
    return AverageOut(symbol=symbol, days=days, count=count, average_close=round(float(avg), 4),
                      from_date=first, to_date=last)


@app.get("/prices/{symbol}", response_model=list[BarOut])
def history(symbol: str, days: int = Query(default=30, ge=1, le=365), session: Session = Depends(get_session)):
    rows = session.scalars(select(Price).where(Price.symbol == normalize(symbol))
                           .order_by(Price.day.desc()).limit(days)).all()
    return list(reversed(rows))


# ---------- raccolta ----------

@app.post("/collection/run", status_code=202)
def run_collection():
    # avvio manuale (utile per i test): parte in background, il risultato si legge in /collection/runs
    if collector.is_running():
        raise HTTPException(status_code=409, detail="collection already running")
    threading.Thread(target=collector.collect, args=("manual",), daemon=True).start()
    return {"status": "started"}


@app.get("/collection/runs", response_model=list[RunOut])
def runs(limit: int = Query(default=10, ge=1, le=100), session: Session = Depends(get_session)):
    return session.scalars(select(CollectionRun).order_by(CollectionRun.id.desc()).limit(limit)).all()
