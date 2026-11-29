"""Un piccolo client gRPC per provare ApplyOrder a mano, dall'interno del container.

    docker compose exec portfolio python -m app.grpc_cli ORDER_ID EMAIL SYMBOL BUY|SELL QTY PRICE_CENTS
"""
import sys

import grpc

import portfolio_pb2
import portfolio_pb2_grpc

order_id, email, symbol, side, qty, price = sys.argv[1:7]
with grpc.insecure_channel("localhost:50051") as channel:
    stub = portfolio_pb2_grpc.PortfolioStub(channel)          # lo stub: chiamata remota come una locale
    try:
        reply = stub.ApplyOrder(
            portfolio_pb2.ApplyOrderRequest(order_id=order_id, email=email, symbol=symbol,
                                            side=portfolio_pb2.Side.Value(side), quantity=int(qty),
                                            price_cents=int(price), price_date="manual"),
            timeout=2, metadata=[("x-request-id", f"cli-{order_id}")])
        print(portfolio_pb2.ApplyOrderReply.Status.Name(reply.status), f"reason='{reply.reason}'",
              f"cash={reply.cash_cents / 100:.2f}", f"position={reply.position}", f"duplicate={reply.duplicate}")
    except grpc.RpcError as error:
        print("gRPC error:", error.code().name, error.details())
