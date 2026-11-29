# gli endpoint
import time
import uuid
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import Base, engine, get_session
from app.logs import request_id, setup_logging
from app.models import User
from app.schemas import UserIn, UserOut

Base.metadata.create_all(engine)        # crea le tabelle mancanti all'avvio
log = setup_logging()
app = FastAPI(title="users")


@app.middleware("http")
async def with_request_id(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())   # lo riceve o lo crea
    token = request_id.set(rid)
    start = time.perf_counter()
    try:
        response = await call_next(request)
        log.info("%s %s -> %s (%.0f ms)", request.method, request.url.path,
                 response.status_code, (time.perf_counter() - start) * 1000)
    finally:
        request_id.reset(token)
    response.headers["X-Request-ID"] = rid
    return response


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/users", response_model=UserOut, status_code=201)
def register(data: UserIn, response: Response, session: Session = Depends(get_session)):
    email = data.email.lower()
    user = session.get(User, email)
    if user is not None:                       # richiesta ripetuta: stessa risposta, nessun duplicato
        if user.deleted_at is not None:
            raise HTTPException(status_code=409, detail="user deleted")
        response.status_code = 200
        return user
    session.add(User(email=email))
    try:
        session.commit()
        log.info("user registered: %s", email)
    except IntegrityError:                     # due registrazioni concorrenti: vince la PRIMARY KEY
        session.rollback()
        response.status_code = 200
    return session.get(User, email)


@app.get("/users/{email}", response_model=UserOut)
def get_user(email: str, session: Session = Depends(get_session)):
    user = session.get(User, email.lower())
    if user is None or user.deleted_at is not None:
        raise HTTPException(status_code=404, detail="user not found")
    return user


@app.delete("/users/{email}", status_code=204)
def delete_user(email: str, session: Session = Depends(get_session)):
    user = session.get(User, email.lower())
    if user is None:
        raise HTTPException(status_code=404, detail="user not found")
    if user.deleted_at is None:                # cancellare due volte = stesso stato: idempotente
        user.deleted_at = datetime.now(timezone.utc)
        session.commit()
        log.info("user deleted: %s", email)
