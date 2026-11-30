# le chiamate REST a users e market-data: timeout, retry con pausa crescente, request-id propagato
import logging
import time
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import httpx

from app.config import CALL_ATTEMPTS, CALL_TIMEOUT, MARKET_URL, PAUSE, SERVICE_NAME, USERS_URL
from app.logs import request_id

log = logging.getLogger(SERVICE_NAME)


class Unavailable(Exception):
    """Un servizio chiamato non ha risposto (o ha risposto 5xx) dopo tutti i tentativi."""

    def __init__(self, service: str):
        super().__init__(f"{service} unavailable")
        self.service = service


def _get(service: str, url: str) -> httpx.Response:
    # GET è di sola lettura: ripeterla è sempre sicuro
    headers = {"X-Request-ID": request_id.get()}
    for attempt in range(1, CALL_ATTEMPTS + 1):
        try:
            response = httpx.get(url, headers=headers, timeout=CALL_TIMEOUT)
            if response.status_code < 500:
                return response
            log.warning("%s answered %d (attempt %d/%d)", service, response.status_code, attempt, CALL_ATTEMPTS)
        except httpx.TransportError as error:              # rifiutata, nessuna risposta, interrotta
            log.warning("%s: %s (attempt %d/%d)", service, type(error).__name__, attempt, CALL_ATTEMPTS)
        if attempt < CALL_ATTEMPTS:
            time.sleep(PAUSE * attempt)
    raise Unavailable(service)


def user_exists(email: str) -> bool:
    return _get("users", f"{USERS_URL}/users/{email}").status_code != 404


def latest_price(symbol: str) -> tuple[int, date] | None:
    """L'ultima chiusura in centesimi e la sua data; None se market-data non ha prezzi per il simbolo."""
    response = _get("market-data", f"{MARKET_URL}/prices/{symbol}/latest")
    if response.status_code == 404:
        return None
    response.raise_for_status()
    body = response.json()
    cents = int((Decimal(str(body["close"])) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if body.get("stale"):
        log.warning("price of %s is stale: %s, expected %s", symbol, body["date"], body["expected_date"])
    return cents, date.fromisoformat(body["date"])
