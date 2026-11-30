# gli endpoint di orders: riceve l'ordine, lo registra, lo fa eseguire, restituisce l'esito
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.clients import Unavailable
from app.db import Base, SessionLocal, engine, get_session
from app.logs import add_request_id_middleware, setup_logging
from app.models import Order
from app.processing import process, start_recovery
from app.schemas import OrderIn, OrderOut

Base.metadata.create_all(engine)
log = setup_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    start_recovery()
    yield


app = FastAPI(title="orders", lifespan=lifespan)
add_request_id_middleware(app, log)


def to_out(o: Order) -> OrderOut:
    return OrderOut(id=o.id, idempotency_key=o.idempotency_key, email=o.email, symbol=o.symbol, side=o.side,
                    quantity=o.quantity, status=o.status, reason=o.reason,
                    price=o.price_cents / 100 if o.price_cents is not None else None,
                    price_cents=o.price_cents, price_date=o.price_date,
                    cash_after=o.cash_after_cents / 100 if o.cash_after_cents is not None else None,
                    position_after=o.position_after, created_at=o.created_at, updated_at=o.updated_at)


def find_by_key(session: Session, key: str) -> Order | None:
    return session.scalars(select(Order).where(Order.idempotency_key == key)).first()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/orders", response_model=OrderOut, status_code=201)
def place_order(data: OrderIn, response: Response,
                idempotency_key: str | None = Header(default=None, max_length=200)):
    email, symbol = data.email.lower(), data.symbol.upper()

    # 1. registra l'ordine come PENDING (o ritrova quello con la stessa Idempotency-Key)
    with SessionLocal() as session:
        order = find_by_key(session, idempotency_key) if idempotency_key else None
        created = False
        if order is None:
            new_id = str(uuid.uuid4())
            inserted = session.execute(
                insert(Order).values(id=new_id, idempotency_key=idempotency_key, email=email, symbol=symbol,
                                     side=data.side, quantity=data.quantity, status="PENDING", reason="")
                .on_conflict_do_nothing(index_elements=["idempotency_key"])   # due richieste uguali insieme
                .returning(Order.id)).scalar_one_or_none()
            session.commit()
            if inserted is None:                              # l'altra richiesta ha inserito per prima
                order = find_by_key(session, idempotency_key)
            else:
                order, created = session.get(Order, new_id), True
        if not created:
            if (order.email, order.symbol, order.side, order.quantity) != (email, symbol, data.side, data.quantity):
                raise HTTPException(status_code=422, detail="Idempotency-Key already used for a different order")
            response.status_code = 200                        # ripetizione: stesso ordine, nessun nuovo effetto
        order_id, pending = order.id, order.status == "PENDING"
        if created:
            log.info("order %s received: %s %d %s for %s", order_id, data.side, data.quantity, symbol, email)

    # 2. esegue (o riprende) l'ordine; se è già chiuso restituisce solo l'esito salvato
    if pending:
        try:
            process(order_id)
        except Unavailable as error:
            # l'ordine resta PENDING: il client riprova con la stessa chiave (o lo riprende il recupero)
            raise HTTPException(status_code=503, headers={"Retry-After": "5"},
                                detail={"error": str(error), "order_id": order_id, "status": "PENDING"})

    with SessionLocal() as session:
        return to_out(session.get(Order, order_id))


@app.get("/orders/{order_id}", response_model=OrderOut)
def get_order(order_id: str, session: Session = Depends(get_session)):
    order = session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    return to_out(order)


@app.get("/users/{email}/orders", response_model=list[OrderOut])
def user_orders(email: str, limit: int = Query(default=100, ge=1, le=1000),
                session: Session = Depends(get_session)):
    rows = session.scalars(select(Order).where(Order.email == email.lower())
                           .order_by(Order.created_at.desc()).limit(limit)).all()
    return [to_out(o) for o in rows]
