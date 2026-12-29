FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY worker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r /tmp/requirements.txt

COPY crawler /app/crawler
COPY etl /app/etl
COPY ml /app/ml
COPY tests /app/tests
COPY pytest.ini /app/pytest.ini

RUN mkdir -p /app/data/raw /app/data/parquet /app/data/fixtures /app/data/quality /app/data/ml

CMD ["python", "-m", "crawler.daemon", "--mode", "online"]
