FROM python:3.15-slim
RUN pip install --no-cache-dir uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY adapters adapters
COPY connectors connectors
COPY simulator simulator
COPY backend backend
COPY collector collector
# Named volumes take their owner from these folders.
RUN useradd --system --uid 10001 app && mkdir /ca /broker-tls /demo-collector /demo-logins /device-logins /push \
  && chown app /ca /broker-tls /demo-collector /demo-logins /device-logins /push
USER app
ENV PATH=/srv/.venv/bin:$PATH PYTHONPATH=/srv:/srv/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
