FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY services/api/src ./services/api/src
COPY services/api/migrations ./services/api/migrations
COPY alembic.ini ./
COPY packages/domain/src ./packages/domain/src

RUN pip install --no-cache-dir .

ENV PYTHONPATH=/app/services/api/src:/app/packages/domain/src
EXPOSE 8000

CMD ["sh", "-c", "alembic upgrade head && uvicorn orgos_api.main:app --host 0.0.0.0 --port 8000"]
