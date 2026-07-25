FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

WORKDIR /app

RUN addgroup --system app \
    && adduser --system --ingroup app --home /nonexistent app

COPY requirements.txt /app/requirements.txt

RUN pip install --no-cache-dir -r /app/requirements.txt

COPY src /app/src
COPY tests /app/tests

RUN mkdir -p /data/raw /data/canonical /data/research-runs \
    && chown -R app:app /app /data

USER app

EXPOSE 8793

CMD ["python", "-m", "src.mcp_server"]
