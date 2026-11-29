# il server gRPC: traduce le richieste protobuf in chiamate a ledger.apply_order
import logging
import time
from concurrent import futures

import grpc
from sqlalchemy.exc import OperationalError

import portfolio_pb2
import portfolio_pb2_grpc
from app.config import APPLY_DELAY, GRPC_PORT, GRPC_WORKERS, SERVICE_NAME
from app.ledger import InvalidOrder, apply_order
from app.logs import request_id

log = logging.getLogger(SERVICE_NAME)
Status = portfolio_pb2.ApplyOrderReply.Status


class PortfolioServicer(portfolio_pb2_grpc.PortfolioServicer):
    def ApplyOrder(self, request, context):
        metadata = dict(context.invocation_metadata())
        token = request_id.set(metadata.get("x-request-id", "-"))  # il request-id arriva nei metadata
        try:
            outcome = apply_order(
                order_id=request.order_id, email=request.email, symbol=request.symbol,
                side=portfolio_pb2.Side.Name(request.side), quantity=request.quantity,
                price_cents=request.price_cents, price_date=request.price_date)
            if APPLY_DELAY:                      # solo per la demo: la risposta parte in ritardo
                time.sleep(APPLY_DELAY)
            return portfolio_pb2.ApplyOrderReply(
                status=Status.Value(outcome.status), reason=outcome.reason,
                cash_cents=outcome.cash_cents, position=outcome.position, duplicate=outcome.duplicate)
        except InvalidOrder as error:            # errore del chiamante: ripetere non serve
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
        except OperationalError:                 # database non raggiungibile: il chiamante può riprovare
            log.exception("database unavailable")
            context.abort(grpc.StatusCode.UNAVAILABLE, "database unavailable")
        finally:
            request_id.reset(token)


def start_grpc_server() -> grpc.Server:
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=GRPC_WORKERS))
    portfolio_pb2_grpc.add_PortfolioServicer_to_server(PortfolioServicer(), server)
    server.add_insecure_port(f"[::]:{GRPC_PORT}")
    server.start()
    log.info("gRPC server listening on %d", GRPC_PORT)
    return server
