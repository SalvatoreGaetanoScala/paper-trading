# Paper Trading — Homework 1 DSBD 2026/27

Applicazione a microservizi per la compravendita simulata di azioni a prezzi di mercato reali (NYSE, fonte Twelve Data).
Quattro servizi Python/FastAPI, ognuno con il proprio PostgreSQL; la chiamata `orders → portfolio` usa gRPC.

**Gruppo:** Salvatore Gaetano Scala (matricola …) · … · …

La relazione è in [REPORT.md](REPORT.md).

## Servizi

| Servizio | Porta host | Cosa fa | Database |
|---|---|---|---|
| `users` | 8001 | registra, cancella (soft delete) e verifica utenti per email | `db-users` |
| `market-data` | 8002 | watchlist, raccolta giornaliera OHLCV da Twelve Data, ultima chiusura, media | `db-market` |
| `portfolio` | 8003 (REST) · 50051 (gRPC, solo interno) | portafoglio da 10.000 USD, applica gli ordini | `db-portfolio` |
| `orders` | 8004 | riceve gli ordini, li fa eseguire, ne salva l'esito | `db-orders` |

Ogni database è su una rete raggiungibile solo dal proprio servizio; i servizi si parlano sulla rete `default`.

## Avvio

Prerequisiti: Docker con Docker Compose v2, una API key gratuita di [Twelve Data](https://twelvedata.com) (piano Basic).

```bash
git clone https://github.com/SalvatoreGaetanoScala/paper-trading.git
cd paper-trading
cp .env.example .env          # poi apri .env e scrivi una password e la tua TWELVEDATA_API_KEY
docker compose up -d --build
docker compose ps             # 8 container; i 4 database "healthy"
```

Log (ogni riga porta il nome del servizio e il request-id): `docker compose logs -f orders portfolio`.
Spegnere mantenendo i dati: `docker compose down` · cancellando anche i dati: `docker compose down -v`.

## Esempio completo

```bash
# 1. utente, portafoglio, titolo seguito (la prima volta scarica 30 giorni di storico)
curl -X POST localhost:8001/users -H 'Content-Type: application/json' -d '{"email":"ada@example.org"}'
curl -X POST localhost:8003/portfolios -H 'Content-Type: application/json' -d '{"email":"ada@example.org"}'
curl -X POST localhost:8002/watchlist/ada@example.org -H 'Content-Type: application/json' -d '{"symbol":"AAPL"}'

# 2. ordine (ripetendo la stessa Idempotency-Key si riceve lo stesso ordine, senza eseguirlo di nuovo)
curl -i -X POST localhost:8004/orders -H 'Content-Type: application/json' -H 'Idempotency-Key: ada-001' \
     -d '{"email":"ada@example.org","symbol":"AAPL","side":"BUY","quantity":5}'

# 3. consultazione
curl localhost:8004/users/ada@example.org/orders
curl localhost:8003/portfolios/ada@example.org
curl localhost:8003/portfolios/ada@example.org/check      # verifica delle invarianti
```

## API

Tutte le risposte includono l'header `X-Request-ID` (riusato se inviato dal client, generato altrimenti).

### users — `:8001`
| Metodo | Percorso | Risposte |
|---|---|---|
| POST | `/users` `{"email"}` | 201 creato · 200 già esistente · 409 utente cancellato |
| GET | `/users/{email}` | 200 · 404 (anche se cancellato) |
| DELETE | `/users/{email}` | 204 (idempotente, soft delete) · 404 mai esistito |

### market-data — `:8002`
| Metodo | Percorso | Note |
|---|---|---|
| POST | `/watchlist/{email}` `{"symbol"}` | 201 · 200 se già seguito · 404 utente o simbolo sconosciuto; `history_loaded` dice se lo storico è arrivato |
| GET | `/watchlist/{email}` | simboli seguiti |
| DELETE | `/watchlist/{email}/{symbol}` | 204, idempotente |
| GET | `/prices/{symbol}/latest` | ultima chiusura con `date`, `expected_date` e `stale` (true se manca almeno una seduta) |
| GET | `/prices/{symbol}/average?days=N` | media delle chiusure delle ultime N sedute salvate |
| GET | `/prices/{symbol}?days=N` | barre OHLCV |
| POST | `/collection/run` | avvia una raccolta manuale (202; 409 se già in corso) |
| GET | `/collection/runs` | esito delle ultime raccolte: stato, simboli ok/saltati/falliti, chiamate alla fonte |

### portfolio — `:8003` (REST) e `portfolio:50051` (gRPC, `proto/portfolio.proto`)
| Metodo | Percorso | Note |
|---|---|---|
| POST | `/portfolios` `{"email"}` | 201 aperto con 10.000 USD · 200 già aperto · 404 utente inesistente |
| GET | `/portfolios/{email}` | cash e posizioni |
| GET | `/portfolios/{email}/check` | ricalcola cash e posizioni dagli ordini applicati e li confronta con quelli salvati |
| gRPC | `Portfolio.ApplyOrder` | idempotente per `order_id`; client manuale: `docker compose exec portfolio python -m app.grpc_cli ID EMAIL SYM BUY 1 35854` |

### orders — `:8004`
| Metodo | Percorso | Note |
|---|---|---|
| POST | `/orders` `{"email","symbol","side":"BUY"\|"SELL","quantity"}` + header `Idempotency-Key` | 201 nuovo · 200 ripetizione · 422 chiave già usata per un ordine diverso · 503 servizio a valle non disponibile: l'ordine resta `PENDING`, si riprova con la stessa chiave |
| GET | `/orders/{id}` | un ordine, con stato, motivo, prezzo e data della chiusura usata |
| GET | `/users/{email}/orders` | gli ordini di un utente, dal più recente |

## Test

Lo script usa solo la libreria standard di Python e crea utenti nuovi a ogni esecuzione.

```bash
python3 tests/run_tests.py            # funzionali, duplicati, concorrenza, invarianti (~10 s)
python3 tests/run_tests.py --faults   # anche guasti iniettati: ferma e riavvia container (~2-3 min)
```

Con `--faults` lo script spegne `portfolio`, `users` e `market-data`, simula una risposta gRPC persa
(`APPLY_DELAY=3` contro una deadline di 2 s) e verifica che ogni ordine venga applicato una sola volta.
L'output di un'esecuzione completa è in [tests/results.txt](tests/results.txt).

Demo manuale della risposta persa:
```bash
APPLY_DELAY=3 docker compose up -d portfolio      # portfolio applica ma risponde dopo la deadline
# POST /orders → 503 PENDING, ma il portafoglio è già cambiato
docker compose up -d portfolio                    # di nuovo APPLY_DELAY=0
# stesso POST con la stessa chiave → 200 EXECUTED, nessuna seconda applicazione
```

## Struttura

```
compose.yaml        .env.example        proto/portfolio.proto
users/  market-data/  portfolio/  orders/      # Dockerfile, requirements.txt, app/
tests/run_tests.py  tests/results.txt
REPORT.md
```

## Configurazione

Variabili principali (valori di default in `*/app/config.py`): `TWELVEDATA_API_KEY`, `POSTGRES_PASSWORD` (in `.env`);
`COLLECT_AT` (orario della raccolta, ora di New York, default 17:30); `GRPC_TIMEOUT` (deadline ApplyOrder, 2 s);
`CALL_TIMEOUT`/`CALL_ATTEMPTS` (chiamate REST, 2 s × 3); `RECOVER_EVERY`/`RECOVER_AFTER` (ripresa dei `PENDING`, 30 s).
