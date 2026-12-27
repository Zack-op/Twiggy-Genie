# Twiggy-Genie

Twiggy-Genie is a Python 3.13 FastAPI project backed by PostgreSQL 17. It includes the restaurant and dish foundation, Commerce REST API, authenticated Streamable HTTP MCP adapter, and the chat-first Genie web application. Live Genie model responses require server-side Groq Free configuration and available quota; no deployment is claimed.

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

## Genie local application

The Genie frontend uses Next.js 16, React, and TypeScript. Its primary experience is a conversational assistant, not a restaurant catalogue storefront. The browser sends chat turns to the same-origin Next.js server. That server calls GroqCloud's OpenAI-compatible Responses API and the authenticated Twiggy MCP endpoint; only profile reads and updates use the existing authenticated REST profile endpoint. Commerce calls continue to use the eight tools discovered from Twiggy MCP.

From the repository root, start PostgreSQL if needed, confirm the database is already migrated to the current Alembic head, and run:

```powershell
.\run-genie.ps1
```

The launcher checks Node, the lockfile, PostgreSQL reachability, and the applied migration. It starts the existing `db` Compose service when PostgreSQL is down, then starts FastAPI and Next.js only when their local ports are free. It never migrates or seeds. Press Ctrl+C to stop only the FastAPI and Next.js processes that this launcher started; the existing PostgreSQL container and data volume are left running. Use `.\run-genie.ps1 -NoBrowser` from the repository root to skip opening a browser.

To install frontend dependencies explicitly, run `npm ci` from `frontend/`. The lockfile is `frontend/package-lock.json`. The approved Node range is `^22.13.0 || >=24.0.0`; Node 24.16.0 was used for implementation checks.

### Genie environment configuration

The frontend environment template is `frontend/.env.example`. Configure these values in the Next.js server process or a private frontend-local environment file; the backend root `.env` is not automatically loaded by Next.js. Keep the Groq account on its Free tier and do not enable paid billing. Free quota is limited and may change; the application does not enable paid billing, retry requests, or fall back to another model or provider. A quota/rate-limit response is shown to the user and inference stops for that request. Account tier and billing are managed outside this application and cannot be verified or changed by it.

| Variable | Use | Secret? |
| --- | --- | --- |
| `GROQ_API_KEY` | Server-only GroqCloud API key. Required for live model responses. | Yes; set in the Next.js server process or deployment secret store, never in `NEXT_PUBLIC_*`. |
| `GROQ_MODEL` | Required model: `openai/gpt-oss-120b`. | No. |
| `GROQ_BASE_URL` | OpenAI-compatible Groq endpoint: `https://api.groq.com/openai/v1`. | No. |
| `TWIGGY_API_BASE_URL` | Commerce API origin used by the Next.js server; defaults to `http://127.0.0.1:8000`. Its MCP URL is this origin plus `/mcp`. | No; do not include credentials. |
| `DATABASE_URL` | Existing backend PostgreSQL connection, read by FastAPI/Alembic configuration. | Yes; keep it in the private root `.env` or deployment secret store. |
| `MCP_ALLOWED_HOSTS` | Exact backend request host values accepted by MCP. Keep DNS-rebinding checks enabled. | No. |
| `MCP_ALLOWED_ORIGINS` | Exact browser origins allowed to connect to MCP. For local Genie, use the actual origin `http://127.0.0.1:3000` if direct browser access is needed. | No. |

The browser keeps the opaque bearer token in `sessionStorage` for the current tab session. It sends the token to same-origin Next.js routes. The server forwards it only to the authenticated profile endpoint or MCP transport; Groq receives neither the bearer token nor credentials for Twiggy. Configure `GROQ_API_KEY` through the Next.js server process or deployment platform's secret manager. Never use a `NEXT_PUBLIC_` prefix or print the key. Genie sends the full server-held conversation history on each stateless Responses request and uses medium reasoning; internal reasoning output is not streamed to the browser. The OpenAI TypeScript SDK remains the HTTP client, configured with Groq's base URL.

Groq documents the Responses API as beta and documents `stream: true`, function calling, and the selected GPT-OSS 120B model. Groq does not support `previous_response_id` or `store`; Genie does not send either field. Live endpoint compatibility has not been smoke-tested because no live Groq request was authorized. Text chat is implemented now; voice is a separate free-only follow-up and Genie does not claim Hinglish speech output.

Production deployments must serve the Next.js app and keep its server-side MCP connection able to reach the configured Commerce API URL. Reverse proxies must stream `text/event-stream` responses without buffering or caching and allow enough time for model/tool calls. Configure exact `MCP_ALLOWED_HOSTS` and `MCP_ALLOWED_ORIGINS`; do not disable host/origin validation or use public wildcards. No deployment has been performed or verified.

Conversation/turn retry protection and pending previews are held in bounded per-process memory and bound to the authenticated token digest. A deployment must route a user's requests to one Genie process for the conversation lifetime; horizontal multi-replica failover requires a shared-state design before it is enabled. A restart or lost conversation fails closed and requires a fresh preview.

The current MCP contract supports `add_to_cart` and `view_cart` but does not expose line-item quantity update or removal tools. Genie therefore shows authoritative cart quantities and totals and can add through the available tool; it does not fabricate decrement/remove controls. A small MCP contract addition is needed for those cart edits.

Run frontend checks from `frontend/`:

```powershell
npm run lint
npm run typecheck
npm test
npm run build
```
