# Twiggy-Genie

Twiggy-Genie is a Python 3.13 FastAPI project backed by PostgreSQL 17. The current implementation includes the restaurant and dish foundation, the Commerce REST API through order lifecycle, and the authenticated Streamable HTTP MCP adapter (Blueprint phases 1–10). Genie, the evaluation runner, and deployment work remain later phases.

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

The API listens at `http://127.0.0.1:8000`. `GET /health` checks PostgreSQL. The implemented REST routes cover signup/login/logout, evaluation tokens, profile access, city-scoped restaurant search and menus, cart operations, order previews, placement, tracking, and cancellation. Bearer sessions expire after 24 hours by default (`AUTH_SESSION_TTL_HOURS`); lifecycle stages last 30 seconds by default (`LIFECYCLE_STAGE_SECONDS`) and the worker polls every second (`LIFECYCLE_POLL_SECONDS`). These are validated settings from `.env` or the process environment.

## MCP server

The same FastAPI process serves the official Python MCP SDK over Streamable HTTP at `http://127.0.0.1:8000/mcp`. Start it with the API command above. Every MCP HTTP request requires `Authorization: Bearer <token>`. Use a token from signup/login or create a fresh evaluation identity:

```powershell
$eval = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/eval/token -ContentType 'application/json' -Body '{"diet":"veg","allergens":[],"city":"Bengaluru","budget":5000}'
$token = $eval.token
```

The bearer token identifies the user for all tools. Do not pass a user ID to a tool. Search and menus, cart writes, preview and order placement all call the existing Commerce services, so safety, ownership, prices, budgets, lifecycle and preview checks stay server-enforced. `place_order` needs the server-generated confirmation ID returned by `preview_order`; totals over ₹2,000 also need an explicit high-value acknowledgement from the client. The boolean acknowledgement is a client assertion, not cryptographic proof of what a human said.

| Tool | Inputs |
| --- | --- |
| `search_restaurants` | Optional `cuisine`, `vegetarian_only`, `min_price_inr`, `max_price_inr`, `min_rating`, `max_eta_minutes`, `spice_level` (`mild`, `medium`, `hot`). |
| `get_menu` | `restaurant_id`. |
| `add_to_cart` | `dish_id`, positive integer `quantity`. |
| `view_cart` | None. |
| `preview_order` | Optional whole-rupee `order_budget_inr`. |
| `place_order` | Required `confirmation_id`; optional `acknowledge_high_value` (defaults to false). |
| `track_order` | `order_id`. |
| `cancel_order` | `order_id`. |

Tool responses use typed structured data. Refusals return stable codes and actionable messages. Restaurant descriptions are not returned.

### MCP Inspector

With the API running and a bearer token available, use the Inspector CLI to verify the connection and discover tools:

```powershell
npx --yes @modelcontextprotocol/inspector --cli --transport http --server-url http://127.0.0.1:8000/mcp --header "Authorization: Bearer $token" --method tools/list --format json
```

To open the Inspector UI instead, omit `--cli`; enter the same endpoint and bearer header in its connection settings. Inspector is a separate developer tool and is not an application dependency.

### Cursor connection

Add the remote server to the private user-level Cursor MCP config (`~/.cursor/mcp.json`) so the token is not checked into the project. Replace the placeholder locally:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://127.0.0.1:8000/mcp",
      "headers": {
        "Authorization": "Bearer <token>"
      }
    }
  }
}
```

For a deployed host, set `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS` to the exact host and browser origins served by that deployment. Their local defaults allow loopback development only; keep DNS-rebinding checks enabled and do not use a wildcard public host allowlist.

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

For PostgreSQL migration checks, set `DATABASE_URL` to the same dedicated test database before running `python -m alembic upgrade head` and `python -m alembic check`. The integration suite covers API contracts, safety refusals, ownership, confirmation replay and concurrency, cart behavior, lifecycle catch-up, and authenticated Streamable HTTP MCP calls.
