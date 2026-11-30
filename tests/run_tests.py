#!/usr/bin/env python3
"""Test end-to-end del paper trading: duplicati, concorrenza, guasti e le tre invarianti.

Uso (dalla cartella del progetto, con i container accesi):
    python3 tests/run_tests.py            # funzionali, duplicati, concorrenza
    python3 tests/run_tests.py --faults   # in più: guasti iniettati con docker compose (circa 2-3 minuti)

Solo libreria standard: nessun pacchetto da installare.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

USERS = os.environ.get("USERS_URL", "http://localhost:8001")
MARKET = os.environ.get("MARKET_URL", "http://localhost:8002")
PORTFOLIO = os.environ.get("PORTFOLIO_URL", "http://localhost:8003")
ORDERS = os.environ.get("ORDERS_URL", "http://localhost:8004")
SYMBOL = "AAPL"
INITIAL = 1_000_000                      # 10.000 USD in centesimi
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # dove sta compose.yaml
RUN = uuid.uuid4().hex[:6]               # per avere utenti nuovi a ogni esecuzione

passed, failed = 0, 0


# ---------------------------------------------------------------- strumenti

def call(method, url, body=None, headers=None, timeout=60):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            return error.code, json.loads(raw) if raw else None
        except ValueError:
            return error.code, raw.decode(errors="replace")


def check(name, condition, detail=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  PASS  {name}")
    else:
        failed += 1
        print(f"  FAIL  {name}  {detail}")


def section(title):
    print(f"\n== {title}")


def order(email, side, quantity, key=None, symbol=SYMBOL):
    headers = {"Idempotency-Key": key} if key else {}
    return call("POST", f"{ORDERS}/orders", {"email": email, "symbol": symbol, "side": side,
                                             "quantity": quantity}, headers)


def all_at_once(functions):
    """Lancia tutte le funzioni nello stesso istante (barriera) e restituisce i risultati."""
    barrier = threading.Barrier(len(functions))

    def run(function):
        barrier.wait()
        return function()

    with ThreadPoolExecutor(max_workers=len(functions)) as pool:
        return list(pool.map(run, functions))


def new_user(tag):
    email = f"test-{RUN}-{tag}@example.org"
    assert call("POST", f"{USERS}/users", {"email": email})[0] in (200, 201), "create user"
    assert call("POST", f"{PORTFOLIO}/portfolios", {"email": email})[0] in (200, 201), "open portfolio"
    status, body = call("POST", f"{MARKET}/watchlist/{email}", {"symbol": SYMBOL})   # assicura un prezzo
    assert status in (200, 201), f"follow {SYMBOL}: {status} {body}"
    return email


def price_cents():
    status, body = call("GET", f"{MARKET}/prices/{SYMBOL}/latest")
    assert status == 200, f"no price for {SYMBOL}: {status} {body}"
    return round(body["close"] * 100)


def invariants(email):
    """Le tre invarianti, viste da portfolio e confrontate con gli ordini salvati da orders."""
    _, chk = call("GET", f"{PORTFOLIO}/portfolios/{email}/check")
    _, pf = call("GET", f"{PORTFOLIO}/portfolios/{email}")
    _, orders = call("GET", f"{ORDERS}/users/{email}/orders?limit=1000")
    executed = [o for o in orders if o["status"] == "EXECUTED"]
    bought = sum(o["quantity"] * o["price_cents"] for o in executed if o["side"] == "BUY")
    sold = sum(o["quantity"] * o["price_cents"] for o in executed if o["side"] == "SELL")
    held = sum(o["quantity"] if o["side"] == "BUY" else -o["quantity"] for o in executed)
    position = next((p["quantity"] for p in pf["positions"] if p["symbol"] == SYMBOL), 0)

    check(f"[{email.split('@')[0]}] 1. cash e quantità mai negative",
          chk["non_negative_ok"] and pf["cash_cents"] >= 0 and position >= 0, chk)
    check(f"[{email.split('@')[0]}] 2. ogni ordine applicato una volta (orders={len(executed)} portfolio={chk['executed_orders']})",
          len(executed) == chk["executed_orders"], chk)
    check(f"[{email.split('@')[0]}] 3. cash = iniziale - acquisti + vendite",
          chk["cash_ok"] and pf["cash_cents"] == INITIAL - bought + sold,
          f"cash={pf['cash_cents']} atteso={INITIAL - bought + sold}")
    check(f"[{email.split('@')[0]}]    posizione = acquistate - vendute ({position})",
          chk["positions_ok"] and position == held, f"posizione={position} attesa={held}")
    check(f"[{email.split('@')[0]}]    nessun ordine rimasto PENDING",
          all(o["status"] != "PENDING" for o in orders))


def compose(*args, env=None):
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, env={**os.environ, **(env or {})},
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_healthy(url, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if call("GET", f"{url}/health", timeout=2)[0] == 200:
                return
        except (urllib.error.URLError, ConnectionError, OSError):
            pass
        time.sleep(1)
    raise RuntimeError(f"{url} non torna su")


# ---------------------------------------------------------------- test

def test_functional():
    section("Funzionali")
    email = new_user("func")
    status, body = order(email, "BUY", 2, key=f"{RUN}-f1")
    check("acquisto valido -> 201 EXECUTED", status == 201 and body["status"] == "EXECUTED", (status, body))
    check("l'ordine salva prezzo e data", body.get("price_cents") and body.get("price_date"), body)
    status, again = order(email, "BUY", 2, key=f"{RUN}-f1")
    check("stessa Idempotency-Key -> 200, stesso ordine", status == 200 and again["id"] == body["id"], (status, again))
    status, _ = order(email, "BUY", 3, key=f"{RUN}-f1")
    check("stessa chiave, ordine diverso -> 422", status == 422, status)
    status, body = order(email, "SELL", 50, key=f"{RUN}-f2")
    check("vendita oltre la posizione -> REJECTED insufficient quantity",
          body["status"] == "REJECTED" and body["reason"] == "insufficient quantity", body)
    status, body = order(email, "BUY", 1000, key=f"{RUN}-f3")
    check("acquisto oltre il cash -> REJECTED insufficient cash",
          body["status"] == "REJECTED" and body["reason"] == "insufficient cash", body)
    status, body = order(email, "BUY", 1, key=f"{RUN}-f4", symbol="ZZZZZZ")
    check("simbolo senza prezzo -> REJECTED no price for symbol",
          body["status"] == "REJECTED" and body["reason"] == "no price for symbol", body)
    status, body = order(f"nobody-{RUN}@example.org", "BUY", 1, key=f"{RUN}-f5")
    check("utente inesistente -> REJECTED user not found",
          body["status"] == "REJECTED" and body["reason"] == "user not found", body)
    status, _ = order(email, "BUY", 0)
    check("quantità 0 -> 422", status == 422, status)
    status, _ = call("POST", f"{ORDERS}/orders", {"email": email, "symbol": SYMBOL, "side": "HOLD", "quantity": 1})
    check("side sconosciuto -> 422", status == 422, status)
    status, body = call("GET", f"{ORDERS}/orders/{again['id']}")
    check("GET /orders/{id}", status == 200 and body["id"] == again["id"], status)
    invariants(email)


def test_duplicates():
    section("Duplicati: 20 richieste identiche nello stesso istante (stessa chiave)")
    email = new_user("dup")
    key = f"{RUN}-dup"
    results = all_at_once([lambda: order(email, "BUY", 1, key=key)] * 20)
    ids = {body["id"] for status, body in results if status in (200, 201)}
    created = sum(1 for status, _ in results if status == 201)
    check("tutte le risposte sono 200/201", all(s in (200, 201) for s, _ in results), [s for s, _ in results])
    check(f"un solo ordine creato (id distinti: {len(ids)}, risposte 201: {created})", len(ids) == 1 and created == 1)
    _, pf = call("GET", f"{PORTFOLIO}/portfolios/{email}")
    position = next((p["quantity"] for p in pf["positions"] if p["symbol"] == SYMBOL), 0)
    check(f"una sola azione comprata (posizione: {position})", position == 1)
    invariants(email)


def test_concurrency():
    p = price_cents()
    section(f"Concorrenza: 20 acquisti da 3 azioni nello stesso istante (prezzo {p / 100:.2f})")
    email = new_user("conc")
    can_buy = min(20, INITIAL // (3 * p))                  # quanti ne entrano nel cash
    results = all_at_once([(lambda i=i: order(email, "BUY", 3, key=f"{RUN}-b{i}")) for i in range(20)])
    executed = sum(1 for _, b in results if b and b.get("status") == "EXECUTED")
    rejected = [b["reason"] for _, b in results if b and b.get("status") == "REJECTED"]
    check(f"eseguiti esattamente {can_buy} (sono {executed})", executed == can_buy)
    check("gli altri rifiutati per insufficient cash", set(rejected) <= {"insufficient cash"}
          and len(rejected) == 20 - can_buy, rejected)

    held = 3 * executed
    section(f"Concorrenza: 20 vendite da 5 azioni nello stesso istante (posizione {held})")
    can_sell = min(20, held // 5)
    results = all_at_once([(lambda i=i: order(email, "SELL", 5, key=f"{RUN}-s{i}")) for i in range(20)])
    executed = sum(1 for _, b in results if b and b.get("status") == "EXECUTED")
    rejected = [b["reason"] for _, b in results if b and b.get("status") == "REJECTED"]
    check(f"eseguite esattamente {can_sell} (sono {executed})", executed == can_sell)
    check("le altre rifiutate per insufficient quantity", set(rejected) <= {"insufficient quantity"}
          and len(rejected) == 20 - can_sell, rejected)
    invariants(email)

    section("Concorrenza: acquisti e vendite mescolati su due utenti, con chiavi ripetute")
    a, b = new_user("mixA"), new_user("mixB")
    jobs = []
    for i in range(10):
        for email in (a, b):
            side = "BUY" if i % 3 else "SELL"
            key = f"{RUN}-{email[:20]}-m{i}"
            jobs += [lambda e=email, s=side, k=key: order(e, s, 2, key=k)] * 2   # ogni ordine inviato due volte
    all_at_once(jobs)
    invariants(a)
    invariants(b)


def test_faults():
    email = new_user("fault")
    try:
        section("Guasto: portfolio spento, poi il client riprova con la stessa chiave")
        compose("stop", "portfolio")
        status, body = order(email, "BUY", 1, key=f"{RUN}-x1")
        check("con portfolio spento -> 503, ordine PENDING", status == 503
              and body["detail"]["status"] == "PENDING", (status, body))
        order_id = body["detail"]["order_id"]
        compose("start", "portfolio")
        wait_healthy(PORTFOLIO)
        status, body = order(email, "BUY", 1, key=f"{RUN}-x1")
        check("riprovando -> 200, stesso ordine, EXECUTED", status == 200 and body["id"] == order_id
              and body["status"] == "EXECUTED", (status, body))
        invariants(email)

        section("Guasto: portfolio spento, il client NON riprova (ripresa automatica, fino a ~70 s)")
        compose("stop", "portfolio")
        status, body = order(email, "BUY", 1, key=f"{RUN}-x2")
        order_id = body["detail"]["order_id"] if status == 503 else None
        check("con portfolio spento -> 503", status == 503, (status, body))
        compose("start", "portfolio")
        wait_healthy(PORTFOLIO)
        final = None
        for _ in range(90):
            _, final = call("GET", f"{ORDERS}/orders/{order_id}")
            if final["status"] != "PENDING":
                break
            time.sleep(1)
        check("orders lo riprende da solo -> EXECUTED", final["status"] == "EXECUTED", final)
        invariants(email)

        section("Guasto: risposta persa (portfolio applica ma risponde dopo la deadline di 2 s)")
        compose("up", "-d", "portfolio", env={"APPLY_DELAY": "3"})
        wait_healthy(PORTFOLIO)
        _, before = call("GET", f"{PORTFOLIO}/portfolios/{email}/check")
        status, body = order(email, "BUY", 1, key=f"{RUN}-x3")
        check("orders non riceve risposta -> 503 PENDING", status == 503, (status, body))
        _, middle = call("GET", f"{PORTFOLIO}/portfolios/{email}/check")
        check("ma portfolio l'ha già applicato (una volta)",
              middle["executed_orders"] == before["executed_orders"] + 1, (before, middle))
        compose("up", "-d", "portfolio", env={"APPLY_DELAY": "0"})
        wait_healthy(PORTFOLIO)
        status, body = order(email, "BUY", 1, key=f"{RUN}-x3")
        check("riprovando -> EXECUTED, con l'esito già salvato", body.get("status") == "EXECUTED", (status, body))
        _, after = call("GET", f"{PORTFOLIO}/portfolios/{email}/check")
        check("nessuna seconda applicazione", after["executed_orders"] == middle["executed_orders"], (middle, after))
        invariants(email)

        for service, url in (("users", USERS), ("market-data", MARKET)):
            section(f"Guasto: {service} spento")
            compose("stop", service)
            status, body = order(email, "BUY", 1, key=f"{RUN}-{service}")
            check(f"con {service} spento -> 503 PENDING", status == 503, (status, body))
            compose("start", service)
            wait_healthy(url)
            status, body = order(email, "BUY", 1, key=f"{RUN}-{service}")
            check("riprovando -> EXECUTED", body.get("status") == "EXECUTED", (status, body))
        invariants(email)
    finally:                                              # rimette tutto com'era, anche se un test fallisce
        compose("up", "-d", "portfolio", env={"APPLY_DELAY": "0"})
        compose("start", "users", "market-data")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--faults", action="store_true", help="anche i guasti (ferma e riavvia container)")
    args = parser.parse_args()
    for url in (USERS, MARKET, PORTFOLIO, ORDERS):
        wait_healthy(url, seconds=10)
    print(f"run {RUN}: utenti test-{RUN}-*@example.org")

    test_functional()
    test_duplicates()
    test_concurrency()
    if args.faults:
        test_faults()

    print(f"\n{passed} passati, {failed} falliti")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
