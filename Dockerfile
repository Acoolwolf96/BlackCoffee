FROM python:3.12-slim-bookworm

WORKDIR /app

COPY blackcoffeeclient/ ./blackcoffeeclient/

ENTRYPOINT ["python", "-m", "blackcoffeeclient"]