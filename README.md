# Cineverse

![CI](https://github.com/spikaa23/cineverse/actions/workflows/ci.yml/badge.svg)

A personal cinema tracking, discovery, and analytics platform built as a modular monorepo.

## Tech Stack

- **Backend:** Python 3.15, FastAPI, SQLAlchemy 2.x (async), psycopg 3, Alembic, Pydantic Settings, Loguru, `uv`
- **Database & Cache:** PostgreSQL 18.7 (native `UUIDv7`), Redis 7.4
- **Frontend:** React 19, TypeScript 6, Vite 8, Tailwind CSS v4, Bun
- **Quality & CI:** Ruff, Pyright, Pytest (`httpx` + `ASGITransport`), ESLint 10, Prettier, GitHub Actions

## Repository Structure

```text
cineverse/
├── apps/
│   ├── api/          # FastAPI backend, SQLAlchemy models, Alembic migrations, tests
│   └── web/          # React + Vite + TypeScript frontend (feature-based architecture)
├── infra/            # Docker Compose (PostgreSQL 18.7 + Redis 7.4)
├── docs/             # Architecture & product documentation
└── .github/          # CI workflows
```

## Quick Start

### Prerequisites

- Docker & Docker Compose
- uv (manages Python & venv autumatically)
- Node.js & Bun

### 1. Environment Setup

```bash
git clone https://github.com/spikaa23/cineverse.git
cd cineverse

cp .env.example .env
cp apps/web/.env.example apps/web/.env
```

### 2. Start Infrastructure & Run Migrations

```bash
docker compose --env-file .env -f infra/docker-compose.yml up -d --wait

cd apps/api
uv sync
uv run alembic upgrade head
```

### 3. Run Backend & Frontend

- **Backend:** ```cd apps/api && uv run uvicorn app.main:app --reload``` --> Swagger UI at http://127.0.0.1:8000/docs
- **Frontend:** ```cd apps/web && bun install && bun run dev``` --> App at http://localhost:5173

_In VS Code, you can also run Tasks: Run Task → Infra: Start PostgreSQL & Redis and Dev: Start Full Stack (API + Web)._

## Quality Checks
```bash
# Backend
cd apps/api && uv run ruff check . && uv run pyright && uv run pytest -v

# Frontend
cd apps/web && bun run lint && bun run build
```

## License
This project is licensed under the MIT License - see the [LICENSE](https://github.com/spikaa23/cineverse?tab=readme-ov-file) file for the details.
