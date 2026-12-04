FROM python:3.11-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.9.26 /uv /bin/uv

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY civilization_graph ./civilization_graph

ENV PYTHONDONTWRITEBYTECODE=1
USER 65534:65534
CMD ["/app/.venv/bin/python", "-m", "civilization_graph", "--host", "0.0.0.0"]
