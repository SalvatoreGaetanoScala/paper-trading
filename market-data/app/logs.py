# log con request-id, e il middleware che lo legge o lo crea per ogni richiesta
import contextvars
import logging
import time
import uuid

from fastapi import FastAPI, Request

from app.config import SERVICE_NAME

request_id = contextvars.ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id.get()   # aggiunge il request-id a ogni riga
        return True


def setup_logging() -> logging.Logger:
    handler = logging.StreamHandler()
    handler.addFilter(RequestIdFilter())
    handler.setFormatter(logging.Formatter(
        f"%(asctime)s %(levelname)s {SERVICE_NAME} [%(request_id)s] %(message)s"))
    logger = logging.getLogger(SERVICE_NAME)
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    logger.propagate = False
    return logger


def add_request_id_middleware(app: FastAPI, log: logging.Logger) -> None:
    @app.middleware("http")
    async def with_request_id(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or str(uuid.uuid4())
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
