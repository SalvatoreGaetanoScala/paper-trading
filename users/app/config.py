# indirizzo del database e nome del servizio
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./users.db")
SERVICE_NAME = "users"
