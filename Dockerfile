FROM node:22-bookworm-slim AS node
FROM python:3.11-bookworm

LABEL org.opencontainers.image.title="Civilization" \
      org.opencontainers.image.source="https://github.com/marcelusfernandes/civilization" \
      org.opencontainers.image.licenses="AGPL-3.0"

# Use the same Node major as local development for Vite 7.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm

# Copy uv from its official image.
COPY --from=ghcr.io/astral-sh/uv:0.9.26 /uv /uvx /bin/

WORKDIR /app

# Copy dependency manifests first so the install layer can be cached.
COPY package.json package-lock.json ./
COPY frontend/package.json frontend/package-lock.json ./frontend/
COPY backend/pyproject.toml backend/uv.lock ./backend/

# Install Node.js and Python dependencies.
RUN npm ci \
  && npm ci --prefix frontend \
  && cd backend && uv sync --frozen --no-install-project

# Copy the source and install the backend project.
COPY . .
RUN cd backend && uv sync --locked

EXPOSE 3000 5001

# Start the frontend and backend together in development mode.
CMD ["npm", "run", "dev"]
