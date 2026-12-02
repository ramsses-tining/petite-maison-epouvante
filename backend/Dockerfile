FROM python:3.12.16-alpine3.23

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml ./
COPY alembic.ini ./
COPY app ./app
COPY migrations ./migrations

# Mettre à niveau les paquets Alpine et le backend de construction Python.
RUN apk upgrade --no-cache \
    && python -m pip install --no-cache-dir --upgrade pip "setuptools>=78.1.1" \
    && python -m pip install --no-cache-dir . \
    && rm -rf /usr/local/lib/python3.12/ensurepip

RUN addgroup -S app \
    && adduser -S -G app app

USER app

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
