FROM node:22-bookworm-slim AS node
FROM python:3.11-bookworm

LABEL org.opencontainers.image.title="Civilization" \
      org.opencontainers.image.source="https://github.com/marcelusfernandes/civilization" \
      org.opencontainers.image.licenses="AGPL-3.0"

# Use the same Node major as local development for Vite 7.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm

# 从 uv 官方镜像复制 uv
COPY --from=ghcr.io/astral-sh/uv:0.9.26 /uv /uvx /bin/

WORKDIR /app

# 先复制依赖描述文件以利用缓存
COPY package.json package-lock.json ./
COPY frontend/package.json frontend/package-lock.json ./frontend/
COPY backend/pyproject.toml backend/uv.lock ./backend/

# 安装依赖（Node + Python）
RUN npm ci \
  && npm ci --prefix frontend \
  && cd backend && uv sync --frozen --no-install-project

# 复制项目源码
COPY . .
RUN cd backend && uv sync --locked

EXPOSE 3000 5001

# 同时启动前后端（开发模式）
CMD ["npm", "run", "dev"]
