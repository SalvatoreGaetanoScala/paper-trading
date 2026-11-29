# gli endpoint REST di portfolio; il server gRPC parte e si ferma con il servizio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.config import INITIAL_CASH_CENTS
from app.db import Base, engine, get_session
from app.grpc_server import start_grpc_server
from app.logs import add_request_id_middleware, setup_logging
from app.models import AppliedOrder, Portfolio, Position
from app.schemas import CheckOut, OpenIn, PortfolioOut, PositionOut
from app.users_client import user_exists

Base.metadata.create_all(engine)
log = setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    server = start_grpc_server()
    yield
    server.stop(grace=5)                  # lascia finire le chiamate in corso


app = FastAPI(title="portfolio", lifespan=lifespan)
add_request_id_middleware(app, log)


def to_out(session: Session, p: Portfolio) -> PortfolioOut:
    positions = session.scalars(select(Position).where(Position.email == p.email, Position.quantity > 0)
                                .order_by(Position.symbol)).all()
    return PortfolioOut(email=p.email, initial_cash=p.initial_cash_cents / 100, cash=p.cash_cents / 100,
                        cash_cents=p.cash_cents, opened_at=p.opened_at,
                        positions=[PositionOut(symbol=x.symbol, quantity=x.quantity) for x in positions])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/portfolios", response_model=PortfolioOut, status_code=201)
def open_portfolio(data: OpenIn, response: Response, session: Session = Depends(get_session)):
    email = data.email.lower()
    if not user_exists(email):                                  # solo per un utente esistente
        raise HTTPException(status_code=404, detail="user not found")
    inserted = session.execute(insert(Portfolio)
                               .values(email=email, initial_cash_cents=INITIAL_CASH_CENTS,
                                       cash_cents=INITIAL_CASH_CENTS)
                               .on_conflict_do_nothing()        # aprire due volte: un solo portafoglio
                               .returning(Portfolio.email)).scalar_one_or_none()
    session.commit()
    if inserted is None:                                        # nessuna riga inserita: esisteva già
        response.status_code = 200                              # idempotente
    else:
        log.info("portfolio opened for %s", email)
    return to_out(session, session.get(Portfolio, email))


@app.get("/portfolios/{email}", response_model=PortfolioOut)
def get_portfolio(email: str, session: Session = Depends(get_session)):
    p = session.get(Portfolio, email.lower())
    if p is None:
        raise HTTPException(status_code=404, detail="portfolio not found")
    return to_out(session, p)


@app.get("/portfolios/{email}/check", response_model=CheckOut)
def check(email: str, session: Session = Depends(get_session)):
    # ricalcola cash e posizioni dagli ordini eseguiti e li confronta con i valori salvati
    email = email.lower()
    p = session.get(Portfolio, email)
    if p is None:
        raise HTTPException(status_code=404, detail="portfolio not found")
    orders = session.scalars(select(AppliedOrder).where(AppliedOrder.email == email)).all()
    executed = [o for o in orders if o.status == "EXECUTED"]
    bought = sum(o.quantity * o.price_cents for o in executed if o.side == "BUY")
    sold = sum(o.quantity * o.price_cents for o in executed if o.side == "SELL")
    expected = p.initial_cash_cents - bought + sold

    expected_qty: dict[str, int] = {}
    for o in executed:
        expected_qty[o.symbol] = expected_qty.get(o.symbol, 0) + (o.quantity if o.side == "BUY" else -o.quantity)
    positions = session.scalars(select(Position).where(Position.email == email)).all()
    stored_qty = {x.symbol: x.quantity for x in positions}
    symbols = set(expected_qty) | set(stored_qty)
    positions_ok = all(expected_qty.get(s, 0) == stored_qty.get(s, 0) for s in symbols)
    non_negative = p.cash_cents >= 0 and all(q >= 0 for q in stored_qty.values())

    return CheckOut(email=email, cash_cents=p.cash_cents, expected_cash_cents=expected,
                    cash_ok=p.cash_cents == expected, positions_ok=positions_ok,
                    non_negative_ok=non_negative, executed_orders=len(executed),
                    rejected_orders=len(orders) - len(executed))
