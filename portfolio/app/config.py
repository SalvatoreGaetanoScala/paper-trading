# configurazione di portfolio
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./portfolio.db")
SERVICE_NAME = "portfolio"

INITIAL_CASH_CENTS = int(os.environ.get("INITIAL_CASH_CENTS", "1000000"))   # 10.000 USD
GRPC_PORT = int(os.environ.get("GRPC_PORT", "50051"))
GRPC_WORKERS = int(os.environ.get("GRPC_WORKERS", "10"))                   # richieste gRPC in parallelo
APPLY_DELAY = float(os.environ.get("APPLY_DELAY", "0"))  # solo per la demo: secondi prima della risposta

# la chiamata a users (apertura del portafoglio)
USERS_URL = os.environ.get("USERS_URL", "http://127.0.0.1:8001")
CALL_TIMEOUT = float(os.environ.get("CALL_TIMEOUT", "2"))
CALL_ATTEMPTS = int(os.environ.get("CALL_ATTEMPTS", "3"))
PAUSE = float(os.environ.get("PAUSE", "0.5"))
