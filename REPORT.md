# Paper Trading — Relazione Homework 1

DSBD 2026/27 · Gruppo: Salvatore Gaetano Scala (matricola …) · … · …
Codice e istruzioni di avvio: [README.md](README.md). Le figure in fondo non rientrano nelle 3 pagine.

## 1. Architettura e scelte progettuali

Abbiamo seguito la scomposizione proposta: **users**, **market-data**, **portfolio**, **orders** (Fig. 1). Ogni servizio
possiede i propri dati e **un proprio PostgreSQL**, collegato a una rete Docker che condivide solo con quel servizio:
nessun servizio può leggere il database di un altro, ma solo chiamarne le API. I servizi comunicano sulla rete
`default`; il gRPC di portfolio (50051) è esposto solo lì, non sull'host.

**Tecnologia.** Python 3.11, FastAPI, SQLAlchemy 2, PostgreSQL 17, httpx, grpcio: lo stesso stack degli esempi del
corso, per concentrarci sui problemi distribuiti. PostgreSQL al posto di SQLite perché servono lock di riga,
vincoli `CHECK` e `INSERT … ON CONFLICT` con più processi concorrenti. Immagine base `python:3.11-slim` (~165 MB contro
~1 GB della completa; `alpine` richiederebbe di compilare grpcio e psycopg con musl). Ogni database ha un
healthcheck e il suo servizio parte solo quando il database è *healthy*; le dipendenze tra servizi invece **non**
sono in `depends_on`: un servizio deve sopravvivere anche se un altro cade a runtime, e lo gestisce con timeout e retry.

**Decisioni principali.**
- *Denaro in centesimi interi* (`BIGINT`): con i float `10000 − 3×358.54` non torna esatto e l'invariante 3 non si
  potrebbe verificare con l'uguaglianza.
- *Portfolio è la fonte di verità del denaro*: è l'unico che modifica cash e posizioni, in un'unica transazione
  locale. Orders salva l'esito che portfolio gli comunica. Per questo non serve un 2PC o una saga: c'è una sola
  scrittura che conta, e il problema si riduce a **farla accadere una e una sola volta** (§2).
- *L'ordine viene registrato prima di essere eseguito*: orders salva l'ordine come `PENDING` con un `order_id`
  (UUID) **prima** di qualsiasi chiamata remota. Quell'id accompagna tutti i tentativi verso portfolio e permette
  di riprendere l'ordine dopo un guasto.
- *Igiene*: ogni richiesta ha un `X-Request-ID` (riusato o generato da un middleware), propagato come header HTTP
  e come metadata gRPC `x-request-id`; compare in ogni riga di log insieme al nome del servizio, così un ordine si
  segue attraverso i quattro servizi.
- *Prezzo*: si usa l'ultima chiusura disponibile, che orders fissa sull'ordine una sola volta, così i retry
  applicano lo stesso prezzo anche se nel frattempo arriva una chiusura nuova.

**Cancellazione di un utente.** È un *soft delete*: users marca `deleted_at` e da quel momento risponde 404. Il
portafoglio **resta** in sola lettura, con tutto lo storico degli ordini (cancellarlo renderebbe incoerenti gli
ordini già registrati in orders, che vive in un altro database). I nuovi ordini sono rifiutati (`user not found`)
perché orders verifica l'utente prima di leggere il prezzo; registrarsi di nuovo con la stessa email restituisce
409, per non riattaccare un vecchio portafoglio a un nuovo utente. Limite: la watchlist dell'utente cancellato
continua a essere raccolta.

**Alternative scartate.** Unire orders e portfolio (avrebbe eliminato la chiamata remota che il testo chiede di
studiare); un database condiviso (accoppiamento e nessun confine tra servizi); REST anche per `ApplyOrder`
(il testo richiede gRPC, che dà in più un contratto tipizzato nel `.proto` e deadline native); `yfinance`
(non è un'API documentata, ma lo scraping di Yahoo).

## 2. Chiamate remote e idempotenza

| Chiamata | Tipo | Timeout × tentativi | Si ripete perché | Se fallisce |
|---|---|---|---|---|
| orders → users `GET /users/{e}` | REST | 2 s × 3, pause 0,5/1 s | lettura | 503, ordine `PENDING` |
| orders → market-data `GET /prices/{s}/latest` | REST | 2 s × 3 | lettura | 503, ordine `PENDING` |
| **orders → portfolio `ApplyOrder`** | **gRPC** | deadline 2 s × 3 | dedup per `order_id` | 503, ordine `PENDING`, ripresa |
| portfolio, market-data → users | REST | 2 s × 3 | lettura | 503 al client |
| market-data → Twelve Data | REST | 10 s × 3, ≥ 8 s tra chiamate | lettura | simbolo `failed`, recuperato dopo |

Si ripetono solo gli errori **temporanei**: errori di trasporto e 5xx per REST, `UNAVAILABLE` e `DEADLINE_EXCEEDED`
per gRPC. Una risposta definitiva (404, `INVALID_ARGUMENT`, 401 della fonte) non si ripete.

**Il punto critico è `ApplyOrder`.** Quando la deadline scade, orders non sa se portfolio è spento o se ha
eseguito l'ordine e la risposta si è persa: i due casi sono indistinguibili. Abbiamo quindi scelto una semantica
**at-least-once** sulla chiamata (si ripete finché non arriva una risposta) resa sicura da una **deduplica lato
server**, che ne fa un effetto *exactly-once*. Portfolio, in **una sola transazione**, legge `applied_orders` per
quell'`order_id`: se c'è, restituisce l'esito salvato con `duplicate=true`. Altrimenti applica l'ordine e inserisce la
riga `applied_orders(order_id PK, esito, cash e posizione dopo)` nella stessa transazione: o accadono entrambe le
cose o nessuna. Il test "risposta persa" (portfolio applica ma risponde dopo 3 s, contro una deadline di 2 s) lo
dimostra: orders risponde 503, il portafoglio è già cambiato, e il retry riceve l'esito salvato senza una seconda
applicazione.

**Client → orders.** `POST /orders` non è idempotente di natura, quindi il client invia una `Idempotency-Key`
(colonna `UNIQUE`). Una ripetizione restituisce lo stesso ordine con 200; la stessa chiave con un corpo diverso dà
422. Se un servizio a valle non risponde, orders risponde **503 con `order_id` e stato `PENDING`** (più
`Retry-After`), e il client riprova con la stessa chiave: la richiesta riprende lo **stesso** ordine. Se il client
non riprova, un thread di orders riprende ogni 30 s gli ordini `PENDING` più vecchi di 30 s (test: ordine
completato da solo dopo il riavvio di portfolio). Lo stato finale si scrive con `UPDATE … WHERE status='PENDING'`:
il primo esito vince e non viene più riscritto.

Le altre scritture sono idempotenti per costruzione: registrazione (PK sull'email), apertura del portafoglio e
watchlist (`INSERT … ON CONFLICT DO NOTHING`), cancellazioni (204 anche se ripetute), prezzi (upsert su
`(symbol, day)`). Le connessioni al database vengono rilasciate **prima** delle chiamate remote, per non tenerle
occupate durante un timeout.

## 3. Richieste concorrenti

| Conflitto | Chi decide |
|---|---|
| Due ordini dello **stesso utente** che spendono lo stesso cash o vendono le stesse azioni | `SELECT … FOR UPDATE` sulla riga del portafoglio: gli ordini di un utente si applicano uno alla volta, utenti diversi restano in parallelo. Ultima difesa: `CHECK (cash_cents >= 0)` e `CHECK (quantity >= 0)` |
| Lo **stesso ordine** applicato due volte insieme (retry del client + ripresa automatica) | ricontrollo di `applied_orders` dopo aver preso il lock; la PK su `order_id` rifiuta il secondo inserimento (`IntegrityError` → si rilegge l'esito) |
| Due richieste con la **stessa Idempotency-Key** nello stesso istante | indice `UNIQUE` + `INSERT … ON CONFLICT DO NOTHING`: una inserisce, l'altra ritrova l'ordine; prezzo fissato con `WHERE price_cents IS NULL`, esito con `WHERE status='PENDING'` |
| Registrazioni, aperture, follow duplicati | PRIMARY KEY |
| Raccolta pianificata e manuale insieme | lock nel processo (una raccolta alla volta); upsert dei prezzi |

Senza il lock, due acquisti concorrenti leggerebbero entrambi 10.000 $ e li spenderebbero due volte. Abbiamo
preferito il lock pessimistico per tre motivi: la contesa è per utente e breve; cash, posizione e riga
`applied_orders` vanno aggiornati insieme; il ricontrollo dopo il lock chiude anche la corsa dei duplicati. Le
alternative avrebbero richiesto un ciclo di retry lato applicazione: lock ottimistico con colonna `version`,
oppure isolamento `SERIALIZABLE`. Le verifiche sono nei test: 20 acquisti simultanei da 3 azioni ne eseguono
**esattamente 9** (quanti ne entrano in 10.000 $ a 358,54); 20 vendite da 5 su 27 azioni ne eseguono
**esattamente 5**; 20 richieste identiche creano **un** ordine. Dopo ogni scenario lo script ricalcola le tre
invarianti, sia da portfolio (`/check`) sia dagli ordini salvati in orders (`tests/results.txt`: 75/75).

## 4. Fonte esterna

**Twelve Data, piano Basic gratuito: 8 crediti al minuto, 800 al giorno**; `/time_series` costa 1 credito per
simbolo. Tutte le chiamate passano da un unico adapter (`source.py`), che le serializza a **≥ 8 s** l'una
dall'altra (al massimo 7,5/min) e conta i crediti usati.

**Frequenza.** Una raccolta al giorno, lun–ven alle **17:30 di New York** (90 minuti dopo la chiusura, 23:30 in
Italia; il fuso `America/New_York` gestisce l'ora legale), più una raccolta all'avvio del servizio. Per ogni
simbolo seguito si chiedono le sedute dall'ultima salvata in poi; si salvano solo quelle fino all'ultima seduta
chiusa, quindi mai una giornata parziale.

**Chiamate e limiti.** Con *S* simboli distinti seguiti: **S chiamate al giorno** (al massimo 3S con tutti i retry),
più **1 chiamata la prima volta** che un simbolo viene seguito da qualcuno, per lo storico di 30 giorni. Un simbolo
già aggiornato costa 0 crediti: la raccolta manuale dei test ha dato `skipped 1, calls 0`. Il limite al minuto non
si supera per costruzione; quello giornaliero regge fino a circa 700 simboli con margine per i nuovi, e la raccolta
dura circa 8·S secondi (50 simboli ≈ 7 minuti). Se arriva comunque un 429, l'adapter attende 61 s e riprova.

**Se la raccolta fallisce o salta un giorno.** Un simbolo fallito non ferma gli altri. Ogni raccolta è registrata
in `collection_runs`, con stato `ok`/`partial`/`failed`, conteggi e chiamate. Poiché si chiede tutto
dall'ultima seduta salvata, la raccolta successiva (il giorno dopo, o al riavvio del servizio) **recupera con
una sola chiamata tutte le sedute mancanti**. Se la fonte è giù quando un utente segue un simbolo nuovo, il
follow riesce lo stesso (`history_loaded: false`) e lo storico arriva con la raccolta successiva.

**Come se ne accorge il client.** `GET /prices/{s}/latest` restituisce `date` (la chiusura usata),
`expected_date` (l'ultima seduta chiusa) e `stale=true` se manca almeno una seduta. Ogni ordine salva `price_date`,
quindi è sempre visibile a quale chiusura è stato eseguito. `GET /collection/runs` espone l'esito delle raccolte.
Con un prezzo vecchio l'ordine viene comunque eseguito, perché il testo prevede il rifiuto solo in assenza di
prezzo, ma la data è sempre esplicita.

**Limiti noti.** Il calendario considera i fine settimana ma non le festività NYSE: dopo una festività `stale` resta
`true` fino alla seduta successiva, e la raccolta spende una chiamata per simbolo senza trovare dati nuovi. La
ripresa dei `PENDING` presuppone una sola istanza di orders; con più repliche servirebbe `FOR UPDATE SKIP LOCKED`.

---

## Figure

**Fig. 1 — Architettura e reti Docker**

```mermaid
flowchart LR
    C([client / curl / tests]) -->|REST :8004| O[orders]
    C -->|REST :8001| U[users]
    C -->|REST :8002| M[market-data]
    C -->|REST :8003| P[portfolio]
    O -->|REST GET utente| U
    O -->|REST GET ultima chiusura| M
    O ==>|gRPC ApplyOrder :50051| P
    P -->|REST GET utente| U
    M -->|REST GET utente| U
    M -->|HTTPS ogni giorno 17:30 NY| T[(Twelve Data)]
    U --- DU[(db-users)]
    M --- DM[(db-market)]
    P --- DP[(db-portfolio)]
    O --- DO[(db-orders)]
    subgraph net ["rete default"]
      U
      M
      P
      O
    end
```
Ogni `db-*` è su una rete propria (`users-db`, `market-db`, `portfolio-db`, `orders-db`) condivisa solo con il suo servizio.

**Fig. 2 — Inserimento di un ordine con risposta persa e retry**

```mermaid
sequenceDiagram
    participant C as client
    participant O as orders
    participant U as users
    participant M as market-data
    participant P as portfolio
    C->>O: POST /orders (Idempotency-Key k)
    O->>O: INSERT ordine PENDING (order_id, UNIQUE k)
    O->>U: GET /users/{email}
    U-->>O: 200
    O->>M: GET /prices/AAPL/latest
    M-->>O: close 358.54 del 2026-11-27
    O->>O: fissa prezzo e data sull'ordine
    O->>P: ApplyOrder(order_id) deadline 2 s
    P->>P: BEGIN, FOR UPDATE, applica, INSERT applied_orders, COMMIT
    P--xO: risposta oltre la deadline
    O->>P: ApplyOrder(stesso order_id)
    P-->>O: esito salvato, duplicate=true
    O->>O: UPDATE status=EXECUTED WHERE status='PENDING'
    O-->>C: 201 EXECUTED (prezzo, data, cash dopo)
    Note over C,O: se tutti i tentativi falliscono: 503 PENDING;<br/>il client riprova con la stessa chiave, oppure la ripresa automatica completa l'ordine
```

**Fig. 3 — Stati di un ordine in orders**

```mermaid
stateDiagram-v2
    [*] --> PENDING: POST /orders
    PENDING --> REJECTED: utente inesistente / nessun prezzo / cash o quantità insufficienti
    PENDING --> EXECUTED: portfolio applica
    PENDING --> PENDING: servizio non disponibile (503), retry o ripresa
    EXECUTED --> [*]
    REJECTED --> [*]
```
