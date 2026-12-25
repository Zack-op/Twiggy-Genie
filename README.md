# Twiggy-Genie

Twiggy-Genie is a Python 3.13 FastAPI project backed by PostgreSQL 17. The current implementation includes the restaurant and dish foundation plus the Commerce REST API through order lifecycle (Blueprint phases 1–9). The MCP server, Genie client, evaluation runner, and deployment work are later phases and are not implemented yet.

## Local setup

### PostgreSQL and connection settings

The Compose service is named `db` and publishes PostgreSQL on `127.0.0.1:5433`. Copy `.env.example` to the repository-root `.env`, then set a local `POSTGRES_PASSWORD` and a matching `DATABASE_URL`. The application reads `DATABASE_URL` through centralized Pydantic settings and `python-dotenv`; a process environment value takes precedence over `.env`. Keep the real `.env` private and do not place credentials in source control.

The URL format is `postgresql+psycopg2://<username>:<password>@127.0.0.1:5433/<database>`. URL-encode special characters in the password. Use the username, password, and database configured by the local Compose service.

Start PostgreSQL from the repository root:

```powershell
docker compose up -d --wait db
```

### Install, migrate, and seed

Run these commands from `backend/`:

```powershell
python -m pip install -r requirements.txt
python -m alembic history
python -m alembic current
python -m alembic check
python -m alembic upgrade head
python -m scripts.seed_data
```

`history` lists revisions, `current` shows the applied revision, `check` compares model metadata with the connected schema, and `upgrade head` applies additive migrations. The original foundation revision is `5cc035b9ba81`; the current Commerce API head is `6a7b8c9d0e12`. Keep the foundation revision immutable.

The importer reads the canonical JSON files in the repository `data/` directory, validates the complete input before writing, maps the current dataset's explicit dietary flags, and upserts restaurants and dishes inside one transaction. It preserves `allergens = null` separately from `allergens = []` and reports derived food-class counts.

### Run the API

From `backend/`, start the API with:

```powershell
python -m uvicorn app.main:app --reload
```

The API listens at `http://127.0.0.1:8000`. `GET /health` checks PostgreSQL. The implemented route groups cover signup/login/logout, evaluation tokens, profile access, city-scoped restaurant search and menus, cart operations, order previews, placement, tracking, and cancellation. Bearer sessions expire after 24 hours by default (`AUTH_SESSION_TTL_HOURS`); lifecycle stages last 30 seconds by default (`LIFECYCLE_STAGE_SECONDS`) and the worker polls every second (`LIFECYCLE_POLL_SECONDS`). All three values are validated settings from `.env` or the process environment.

## Tests

Run pure policy tests from `backend/`:

```powershell
python -m pytest tests/test_policies.py
```

PostgreSQL integration tests require `TWIGGY_TEST_DATABASE_URL` to point to a dedicated database whose name contains `_test`. The test fixture refuses other names. Do not point it at the developer database. Example variable shape, with local credentials supplied privately:

```text
TWIGGY_TEST_DATABASE_URL=postgresql+psycopg2://<username>:<password>@127.0.0.1:5433/<dedicated_test_database>
```

Then run the suite from `backend/`:

```powershell
python -m pytest
```

For PostgreSQL migration checks, set `DATABASE_URL` to the same dedicated test database before running `python -m alembic upgrade head` and `python -m alembic check`. The integration suite covers API contracts, safety refusals, ownership, confirmation replay and concurrency, cart behavior, and lifecycle catch-up.
