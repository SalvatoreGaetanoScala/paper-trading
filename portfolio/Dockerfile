# Contesto di build: la cartella principale (serve proto/, condiviso con orders)
FROM python:3.11-slim

WORKDIR /app

# I pacchetti, installati di nuovo solo quando requirements.txt cambia
COPY portfolio/requirements.txt .
RUN pip install -r requirements.txt

# Il contratto gRPC, compilato in portfolio_pb2.py e portfolio_pb2_grpc.py
COPY proto/ proto/
RUN python -m grpc_tools.protoc -I proto --python_out=. --grpc_python_out=. proto/portfolio.proto

# Il codice del servizio
COPY portfolio/app/ app/

# REST sulla 8000, gRPC sulla 50051 (avviato da main.py)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
