# la chiamata a users: l'utente esiste? (stesso schema di catalogue.py del prof)
import time

import httpx
from fastapi import HTTPException

from app.config import CALL_ATTEMPTS, CALL_TIMEOUT, PAUSE, USERS_URL
from app.logs import request_id


def user_exists(email: str) -> bool:
    headers = {"X-Request-ID": request_id.get()}          # il request-id prosegue verso users
    for attempt in range(1, CALL_ATTEMPTS + 1):
        try:
            response = httpx.get(f"{USERS_URL}/users/{email}", headers=headers, timeout=CALL_TIMEOUT)
        except httpx.TransportError:                       # rifiutata, nessuna risposta, interrotta
            if attempt == CALL_ATTEMPTS:
                raise HTTPException(status_code=503, detail="users unavailable")
            time.sleep(PAUSE * attempt)
            continue
        if response.status_code == 404:                    # una risposta: l'utente non c'è
            return False
        if response.status_code >= 500 and attempt < CALL_ATTEMPTS:
            time.sleep(PAUSE * attempt)
            continue
        if response.status_code >= 500:
            raise HTTPException(status_code=503, detail="users unavailable")
        return True
    return False
