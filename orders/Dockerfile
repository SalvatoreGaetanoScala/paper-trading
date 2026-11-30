FROM python:3.11-slim
WORKDIR /app
COPY orders/requirements.txt .
RUN pip install -r requirements.txt
# lo stesso .proto di portfolio: qui genera lo stub del client
COPY proto/ proto/
RUN python -m grpc_tools.protoc -I proto --python_out=. --grpc_python_out=. proto/portfolio.proto
COPY orders/app/ app/
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
