# configurazione di market-data: database, dove sta users, la fonte esterna, quando raccogliere
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./market.db")
SERVICE_NAME = "market-data"

# la chiamata a users (per sapere se un utente esiste)
USERS_URL = os.environ.get("USERS_URL", "http://127.0.0.1:8001")
CALL_TIMEOUT = float(os.environ.get("CALL_TIMEOUT", "2"))
CALL_ATTEMPTS = int(os.environ.get("CALL_ATTEMPTS", "3"))
PAUSE = float(os.environ.get("PAUSE", "0.5"))            # secondi prima del secondo tentativo

# la fonte esterna: Twelve Data, piano Basic (8 crediti al minuto, 800 al giorno)
TWELVEDATA_URL = os.environ.get("TWELVEDATA_URL", "https://api.twelvedata.com")
TWELVEDATA_API_KEY = os.environ.get("TWELVEDATA_API_KEY", "")
SOURCE_TIMEOUT = float(os.environ.get("SOURCE_TIMEOUT", "10"))
SOURCE_ATTEMPTS = int(os.environ.get("SOURCE_ATTEMPTS", "3"))
SOURCE_MIN_INTERVAL = float(os.environ.get("SOURCE_MIN_INTERVAL", "8"))  # 1 chiamata ogni 8 s = 7,5 al minuto
RATE_LIMIT_WAIT = float(os.environ.get("RATE_LIMIT_WAIT", "61"))         # dopo un 429: aspetta il minuto dopo
HISTORY_DAYS = int(os.environ.get("HISTORY_DAYS", "30"))                 # storico quando si segue un simbolo

# la raccolta giornaliera, in ora di New York (la borsa chiude alle 16:00)
COLLECT_AT = os.environ.get("COLLECT_AT", "17:30")                       # = 23:30 in Italia
COLLECT_ON_STARTUP = os.environ.get("COLLECT_ON_STARTUP", "true") == "true"  # recupera i giorni persi
