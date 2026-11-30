FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml ./
COPY services/api ./services/api
COPY packages/domain ./packages/domain

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "orgos_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
