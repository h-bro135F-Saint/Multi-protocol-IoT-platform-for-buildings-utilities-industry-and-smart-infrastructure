FROM python:3.13-slim
RUN pip install --no-cache-dir uv
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY adapters adapters
COPY connectors connectors
COPY simulator simulator
COPY backend backend
RUN useradd --system app && mkdir /state && chown app /state
USER app
ENV PATH=/srv/.venv/bin:$PATH PYTHONPATH=/srv:/srv/backend PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
