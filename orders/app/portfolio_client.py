# il client gRPC verso portfolio: deadline per tentativo, retry solo su errori temporanei
import logging
import time
from datetime import date

import grpc

import portfolio_pb2
import portfolio_pb2_grpc
from app.clients import Unavailable
from app.config import GRPC_ATTEMPTS, GRPC_TIMEOUT, PAUSE, PORTFOLIO_GRPC, SERVICE_NAME
from app.logs import request_id

log = logging.getLogger(SERVICE_NAME)

# un solo canale per tutto il servizio: si riconnette da solo se portfolio riparte
_channel = grpc.insecure_channel(PORTFOLIO_GRPC)
_stub = portfolio_pb2_grpc.PortfolioStub(_channel)

# UNAVAILABLE: portfolio giù o il suo database giù. DEADLINE_EXCEEDED: nessuna risposta in tempo,
# ma l'ordine potrebbe essere stato applicato lo stesso. Ripetere è sicuro in entrambi i casi perché
# il tentativo successivo porta lo STESSO order_id e portfolio non lo applica due volte.
RETRYABLE = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED}


class InvalidOrder(Exception):
    """portfolio ha rifiutato la richiesta come malformata: ripeterla non serve."""


def apply_order(order_id: str, email: str, symbol: str, side: str,
                quantity: int, price_cents: int, price_date: date):
    request = portfolio_pb2.ApplyOrderRequest(
        order_id=order_id, email=email, symbol=symbol, side=portfolio_pb2.Side.Value(side),
        quantity=quantity, price_cents=price_cents, price_date=price_date.isoformat())
    metadata = (("x-request-id", request_id.get()),)       # il request-id prosegue nei metadata gRPC
    for attempt in range(1, GRPC_ATTEMPTS + 1):
        try:
            return _stub.ApplyOrder(request, timeout=GRPC_TIMEOUT, metadata=metadata)
        except grpc.RpcError as error:
            code = error.code()
            if code == grpc.StatusCode.INVALID_ARGUMENT:
                raise InvalidOrder(error.details())
            log.warning("ApplyOrder %s: %s (attempt %d/%d)", order_id, code.name, attempt, GRPC_ATTEMPTS)
            if code not in RETRYABLE:
                raise Unavailable("portfolio")
            if attempt < GRPC_ATTEMPTS:
                time.sleep(PAUSE * attempt)
    raise Unavailable("portfolio")


def status_name(reply) -> str:
    return portfolio_pb2.ApplyOrderReply.Status.Name(reply.status)
