# configurazione di orders
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./orders.db")
SERVICE_NAME = "orders"

# chiamate REST a users e market-data: timeout, tentativi, pausa crescente tra i tentativi
USERS_URL = os.environ.get("USERS_URL", "http://127.0.0.1:8001")
MARKET_URL = os.environ.get("MARKET_URL", "http://127.0.0.1:8002")
CALL_TIMEOUT = float(os.environ.get("CALL_TIMEOUT", "2"))
CALL_ATTEMPTS = int(os.environ.get("CALL_ATTEMPTS", "3"))
PAUSE = float(os.environ.get("PAUSE", "0.5"))

# chiamata gRPC a portfolio: deadline per tentativo e numero di tentativi
PORTFOLIO_GRPC = os.environ.get("PORTFOLIO_GRPC", "127.0.0.1:50051")
GRPC_TIMEOUT = float(os.environ.get("GRPC_TIMEOUT", "2"))
GRPC_ATTEMPTS = int(os.environ.get("GRPC_ATTEMPTS", "3"))

# ripresa degli ordini rimasti PENDING (es. portfolio giù e client che non riprova)
RECOVER_EVERY = float(os.environ.get("RECOVER_EVERY", "30"))   # ogni quanti secondi controlla
RECOVER_AFTER = float(os.environ.get("RECOVER_AFTER", "30"))   # età minima di un PENDING da riprendere
