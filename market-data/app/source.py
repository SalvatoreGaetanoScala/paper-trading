# l'adapter verso la fonte esterna (Twelve Data): l'unico punto che la chiama
import logging
import threading
import time
from datetime import date

import httpx

from app.config import (HISTORY_DAYS, PAUSE, RATE_LIMIT_WAIT, SERVICE_NAME, SOURCE_ATTEMPTS,
                        SOURCE_MIN_INTERVAL, SOURCE_TIMEOUT, TWELVEDATA_API_KEY, TWELVEDATA_URL)

log = logging.getLogger(SERVICE_NAME)


class SourceError(Exception):
    """La fonte non ha dato i dati: non raggiungibile, troppi tentativi, chiave errata."""


class UnknownSymbol(SourceError):
    """La fonte ha risposto: il simbolo non esiste. Ripetere non serve."""


_turn = threading.Lock()
_last_call = 0.0
calls_made = 0                      # contatore delle chiamate, per il rapporto sui crediti


def _wait_turn() -> None:
    # una chiamata alla volta, distanziate di SOURCE_MIN_INTERVAL: si resta sotto gli 8 crediti al minuto
    global _last_call, calls_made
    with _turn:
        wait = _last_call + SOURCE_MIN_INTERVAL - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()
        calls_made += 1


def daily_bars(symbol: str, start: date | None = None, outputsize: int = HISTORY_DAYS) -> list[dict]:
    """Le barre giornaliere OHLCV di un simbolo, dalla più vecchia; da start se indicato."""
    if not TWELVEDATA_API_KEY or TWELVEDATA_API_KEY == "metti-qui-la-tua-chiave":
        raise SourceError("TWELVEDATA_API_KEY not set")
    params = {"symbol": symbol, "interval": "1day", "outputsize": outputsize,
              "order": "ASC", "apikey": TWELVEDATA_API_KEY}
    if start is not None:
        params["start_date"] = start.isoformat()

    for attempt in range(1, SOURCE_ATTEMPTS + 1):          # 2. un numero fisso di tentativi
        _wait_turn()
        log.info("twelvedata time_series %s start=%s attempt %d", symbol, start, attempt)
        try:
            response = httpx.get(f"{TWELVEDATA_URL}/time_series", params=params,
                                 timeout=SOURCE_TIMEOUT)    # 1. non aspettare per sempre
            body = response.json()
        except (httpx.TransportError, ValueError) as error:  # nessuna risposta, o risposta illeggibile
            log.warning("twelvedata %s: %s", symbol, error)
            if attempt < SOURCE_ATTEMPTS:
                time.sleep(PAUSE * attempt)                 # 3. pausa crescente; è una GET: ripetere è sicuro
            continue

        if response.status_code == 200 and body.get("status") != "error":
            return [{"day": date.fromisoformat(v["datetime"][:10]),
                     "open": v["open"], "high": v["high"], "low": v["low"], "close": v["close"],
                     "volume": int(float(v.get("volume") or 0))}
                    for v in body.get("values", [])]

        code = int(body.get("code", response.status_code))  # Twelve Data mette il codice anche nel corpo
        message = body.get("message", "")
        if code == 429:                                     # crediti finiti: aspetta il minuto dopo
            log.warning("twelvedata rate limit, waiting %.0f s", RATE_LIMIT_WAIT)
            time.sleep(RATE_LIMIT_WAIT)
            continue
        if code in (400, 404):                              # una risposta: il simbolo non c'è
            raise UnknownSymbol(f"{symbol}: {message}")
        if code >= 500 and attempt < SOURCE_ATTEMPTS:      # errore della fonte: riprova
            time.sleep(PAUSE * attempt)
            continue
        raise SourceError(f"{code} {message}")              # es. 401 chiave errata: ripetere non serve
    raise SourceError(f"{symbol}: no data after {SOURCE_ATTEMPTS} attempts")
