FROM python:3.12-slim

RUN useradd --uid 65532 --no-create-home --shell /usr/sbin/nologin sandbox
WORKDIR /app
COPY services/sandbox/src ./src
COPY packages/domain/src ./packages/domain/src
COPY services/sandbox/entrypoint.sh ./entrypoint.sh
RUN pip install --no-cache-dir fastapi==0.115.12 uvicorn==0.34.0 pydantic==2.11.3 cryptography==45.0.3 \
    && chmod 0555 ./entrypoint.sh \
    && chown -R 65532:65532 /app
ENV PYTHONPATH=/app/src:/app/packages/domain/src PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# The trusted supervisor retains only SETUID/SETGID capabilities; executed code is
# irreversibly dropped to UID/GID 65533 in app.py before user code is evaluated.
ENTRYPOINT ["./entrypoint.sh"]
