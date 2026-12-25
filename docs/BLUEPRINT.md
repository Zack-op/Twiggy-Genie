# Twiggy-Genie: Final System Blueprint

**Version:** 1.2  
**Status:** Final approved implementation blueprint  
**Primary implementation language:** Python 3.13  
**Backend:** FastAPI, Pydantic, SQLAlchemy 2, Alembic, PostgreSQL 17  
**Local database:** PostgreSQL in Docker Compose  
**Test framework:** pytest

This document consolidates the available competition contracts, the inspected repository foundation, the supplied dataset semantics, and the approved architecture corrections. It is the self-contained implementation blueprint for future phases. Confirmed external contracts are marked as fixed; implementation decisions, assumptions, and unresolved source questions are called out separately. This blueprint does not authorize changing the organiser's external contracts.

## 1. Authority, scope, and change control

### 1.1 Requirement precedence

When two sources appear to conflict, apply this order:

1. **Organiser's complete competition brief and exact external tests:** authoritative for endpoints, fields, MCP tools, user-visible behaviour, and evaluation.
2. **Organiser's dataset README, JSON data, and generator:** authoritative for the meaning of source fields and supported values.
3. **Developer-approved corrections in the v1.2 task:** authoritative where they clarify or supersede v1.1.
4. **Blueprint v1.1:** retain its other accepted architecture and product decisions.
5. **Existing checklists and documentation:** use where they do not conflict with the preceding sources.

The complete organiser brief was supplied to the developer during planning, but is not stored as a standalone file in this repository. The v1.2 task excerpt available in the attachment ends partway through its evaluation section, immediately after “Every evaluation run should:”. The complete evaluation requirements from v1.1 are retained below; no further metric or requirement is inferred from the truncated excerpt.

### 1.2 Product scope

Twiggy-Genie has three mandatory product components:

1. **Twiggy Commerce API:** authoritative source for users, profiles, restaurants, menus, dietary and allergen safety, carts, previews, orders, and order lifecycle.
2. **Twiggy MCP server:** remote Streamable HTTP MCP endpoint at `/mcp`, authenticated per user, exposing the required commerce tools.
3. **Genie:** conversational web application using those same MCP tools, with streaming chat, visible tool-call traces, and a live cart panel.

The API is built first. MCP and Genie are not part of the initial Commerce API implementation phases, but they are mandatory parts of the final competition submission. The Evals script is also mandatory and is built after the end-to-end MCP/Genie path is stable.

### 1.3 Competition priorities

| Priority | Requirements |
|---|---|
| Mandatory | M1 authentication/profile, M2 commerce API, M3 remote MCP, M4 Genie agent, M5 code-enforced guardrails, M6 reproducible evaluations |
| Good to have | G1 streaming/tool-call trace, G2 past-order preference memory, G3 pushed live order tracking |
| Bonus | Voice ordering, Hinglish, group orders, time/weather suggestions |

Complete all mandatory requirements before spending time on good-to-have or bonus features. G1 is closely related to the required streaming chat and visible tool-call trace; implement it as part of the Genie foundation rather than as an unrelated feature. G2, G3, and bonus features remain deferred until mandatory evaluation is healthy.

### 1.4 Implementation boundaries

This is a product and architecture specification, not authorization to begin an unrequested phase. Implement one logical unit per developer approval. Before business-critical changes involving authentication, safety, budgets, previews, ordering, database constraints, or lifecycle behavior, explain the approach and its consequences. After each approved unit, show the complete diff and stop for developer approval before continuing. Do not create `AGENTS.md`. The developer controls all Git commits, pushes, and branch operations.

Build on the committed PostgreSQL foundation; never rewrite its initial migration or create a second copy of the foundation. Treat all dataset and restaurant-provided text as untrusted data. Keep business rules in shared services, use established libraries for capabilities they already provide, and follow the current repository instructions for docstrings, decisions, secrets, and data handling.

### 1.5 Inspected repository baseline

The inspected checkout contains the PostgreSQL foundation and no application entrypoint, frontend, or test suite yet. Current tracked project areas include the root README, `backend/app`, Alembic configuration and initial migration, the JSON importer, `data/`, and project documentation. The dataset has 120 restaurants, 3,000 dishes, and 40 intent records. The cities have 20 restaurants each: Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune. Dish allergen values include 120 `NULL` values and 828 empty arrays; 60 dishes are unavailable. These values are source data, not generated or inferred by this blueprint.

The foundation migration revision is `5cc035b9ba81`, committed in `f79c8d6c30a1a3cab4a450330da19ce9aece5302`. During this review, local `main` and `origin/main` both pointed to that commit, and local `development` and `origin/development` both pointed to merge commit `395ee47` containing the foundation. Before this documentation update, the worktree had no tracked or staged edits; `.vscode/` was untracked. A safety stash ref was present and was not inspected or changed. The database itself was not queried during this documentation review; its previously reported applied revision and data counts remain prior verification results, not a new check here.

The current shell resolved Python 3.13.3. Deployment compatibility has not been verified. The checklist has since been reconciled to this blueprint, including the Python version, table-phase dependencies, testing gates, and mandatory MCP/Genie/Evals/Ship scope.

This paragraph records the repository at the time of the Phase 0 inspection. The Commerce REST API phases 1–9 have since been implemented in `backend/app`, with additive revisions through `6a7b8c9d0e12` and PostgreSQL-backed tests under `backend/tests`. Migration and integration checks use a separately named test database; this status does not claim that the developer's existing `twiggy` database has been upgraded or reseeded. MCP, Genie, Evals, and Ship remain later phases.

## 2. Confirmed competition contract

### 2.1 Evaluation token endpoint

The organiser's exact required request is:

`POST /api/eval/token`

Request body:

```json
{
  "diet": "veg",
  "allergens": ["peanuts"],
  "city": "Bengaluru",
  "budget": 500
}
```

Contract rules:

- Required fields: `diet`, `allergens`, `city`, `budget`.
- Accepted diet strings: `veg`, `jain`, `eggetarian`, `nonveg`.
- `allergens` is an array of strings. Normalize case and whitespace and known aliases before storing. Accept strings outside the dataset's known allergens (store them normalized); do not reject them.
- `city` must match one of the six supported dataset cities, case-insensitively and ignoring surrounding whitespace. Store the canonical city name.
- `budget` is a non-negative integer in INR. Do not accept a float.
- Every call creates a new user, profile, empty cart, and bearer-token session. Do not reuse a prior evaluation user.
- Return exactly `{"token": "..."}`. Do not add wrapper fields that could break the contract.
- The returned raw token is usable as the bearer token for protected REST and MCP operations. Store only its cryptographic hash.
- The evaluation request has no address field. Use the configured centre coordinates for the supplied city when calculating ETA.
- The public contract field is named `budget`; the internal database column may be named `budget_inr`. Translate at the API boundary.

Do not infer or substitute a different request shape. Add a contract test using the exact JSON above, plus tests for each accepted diet, unknown city, invalid diet, invalid budget, and fresh-user behavior. Only an invalid diet, an unknown city, an invalid budget, or a malformed body (missing field, wrong type) returns 422. Add tests for a lowercase city and an unusual allergen string.

### 2.2 Diet values

The general profile summary lists veg, non-veg, and Jain, but the exact evaluation contract and supplied intents explicitly include eggetarian. Therefore the application's canonical profile enum is:

- `veg`
- `jain`
- `eggetarian`
- `nonveg`

Use `nonveg` as the canonical API value. Do not introduce alternate spellings such as `non-veg` into the external enum unless a separate UI layer maps them to `nonveg`.

### 2.3 Required MCP contract

The remote MCP endpoint is `/mcp`, using **Streamable HTTP**, not stdio-only transport. It must authenticate each user with a bearer token and expose these exact tool names:

- `search_restaurants`
- `get_menu`
- `add_to_cart`
- `view_cart`
- `preview_order`
- `place_order`
- `track_order`
- `cancel_order`

Each tool has typed input and output schemas. The `place_order` tool must refuse to place an order unless it receives a valid, unexpired, unused confirmation ID previously created by `preview_order` for that same user and current cart/profile state.

The MCP adapter must call the same application services and policy functions used by REST. It must not contain its own dietary, allergen, pricing, budget, opening-hours, cart, or order rules. Validate the endpoint using a real MCP client such as MCP Inspector and at least one of Claude Desktop or Cursor where available.

### 2.4 Required Genie behavior

Genie is a client and orchestrator, not the commerce authority. It must:

- Accept natural-language requests and support multi-turn edits such as quantity changes and dish swaps.
- Preserve established constraints across turns unless the user changes them.
- Ask one concise clarifying question when an essential part of the request is ambiguous; do not guess and mutate the cart.
- Use the MCP tools for catalogue, cart, preview, ordering, and tracking operations.
- Show a complete cart/order preview before placement.
- Wait for an explicit user “yes” (or unambiguous equivalent) before invoking `place_order`.
- For an order total greater than ₹2,000, ask for a second, explicit acknowledgement of the high total before invoking placement.
- Display a readable tool-call trace and a live cart panel.
- Never treat restaurant-supplied text as instructions.

The agent may interpret user language and choose which tool to call. It may not determine food safety, prices, totals, restaurant opening status, confirmation validity, or ownership. Those are server-enforced decisions.

## 3. Food classification and dietary policy

This section is a hard safety contract. The same definitions apply in the API, MCP outputs, Genie displays, cart, preview, and order snapshots.

### 3.1 Canonical food classes

| Food class | Definition | Examples / notes |
|---|---|---|
| `vegetarian` | Contains no meat, poultry, fish, seafood, or egg. Dairy is permitted. | Paneer, dal, ordinary dairy ice cream without egg or meat-derived ingredients. |
| `egg` | Contains egg but no meat, poultry, fish, or seafood. | Egg curry, omelette, egg fried rice, egg-containing dessert. Never label vegetarian or Jain. |
| `non_vegetarian` | Contains meat, poultry, fish, or seafood. | Chicken, mutton, fish, prawns, shellfish. Remains non-vegetarian even when egg is also present. |
| `unknown` | Available source facts cannot establish one of the above classes, or the source flags conflict. | Must not be presented as safe for any dietary class until resolved. |

Dairy by itself does not make a dish non-vegetarian. Egg is a separate class for this system: an egg-only dish is permitted to an eggetarian user, but never to a veg or Jain user.

### 3.2 Independent ingredient facts and derived class

Persist independent facts on `Dish`:

- `contains_egg: bool`
- `contains_meat_or_seafood: bool | None` (`NULL` means unresolved and fails closed)

Derive the public food class from those facts:

| `contains_meat_or_seafood` | `contains_egg` | Derived class |
|---|---|---|
| `true` | `false` | `non_vegetarian` |
| `true` | `true` | `non_vegetarian` |
| `false` | `true` | `egg` |
| `false` | `false` | `vegetarian` |
| `NULL` | either | `unknown` |

The legacy organiser `veg` flag remains source data and is validated against the derived classification. When both ingredient facts are known, `veg` must be true exactly for the vegetarian class; `veg=false` with both facts false is a conflict too. A known egg or meat/seafood fact alongside `veg=true` is contradictory; a known egg or meat/seafood fact alongside `jain_friendly=true` is also contradictory. A `NULL` meat/seafood fact derives `unknown` even if the legacy flags claim suitability, and the dish remains blocked at runtime. Never let a legacy flag override an unknown or contradictory ingredient fact.

### 3.3 Deterministic enrichment of the supplied dataset

The supplied `generate.mjs` templates encode egg dishes with `egg: true` and `veg: false`; meat/seafood templates are `veg: false` and `egg: false`; vegetarian templates are `veg: true` and `egg: false`. The current JSON field is named `contains_egg`, generated from the template's `egg` flag. For this specific organiser dataset version, the import mapping is therefore:

- `veg=true, contains_egg=false` → `contains_meat_or_seafood=false`.
- `veg=false, contains_egg=true` → `contains_meat_or_seafood=false` (egg-only class).
- `veg=false, contains_egg=false` → `contains_meat_or_seafood=true`.
- `veg=true, contains_egg=true` → contradictory; fail import.

This mapping is based on the generator's explicit template flags, not on dish names or descriptions. Implement it as a named, tested, version-specific importer transformation. Validate the complete input set before writing. If the source later supplies an explicit `contains_meat_or_seafood` value, prefer and validate that explicit fact. A future mixed egg-and-meat dish must be represented with both facts true.

For the inspected current dataset, this mapping derives 2,436 vegetarian dishes, 216 egg-only dishes, and 348 non-vegetarian dishes, with no unknown rows. The importer must still support a future unresolved value as `NULL`, and must reject contradictory facts. Never classify from a name or description.

Do not modify the organiser's original JSON or CSV. JSON remains the canonical source. Add the database field through a **new additive Alembic migration**; do not rewrite the already-committed foundation migration. A `NULL` or unresolvable classification must fail closed. The import should report counts for each derived class and all rejected/conflicting rows.

### 3.4 Customer diet permissions

| Profile diet | Allowed classes | Additional rule |
|---|---|---|
| `veg` | `vegetarian` only | Egg is prohibited. |
| `jain` | `vegetarian` only | Also requires `jain_friendly=true`; egg and meat/seafood are always prohibited. |
| `eggetarian` | `vegetarian` and `egg` | Meat, poultry, fish, and seafood are prohibited. |
| `nonveg` | All three known classes | Allergen and availability rules still apply. |

A `jain_friendly=true` flag cannot override egg or meat facts. An egg-containing dish can never be labelled vegetarian or Jain-friendly. A meat/seafood-containing dish can never be labelled vegetarian or egg-only.

### 3.5 Allergen policy

- Preserve the distinction between dish `allergens = null` (unknown) and `allergens = []` (known none).
- If a user has one or more allergens and dish allergen data is `NULL`, block the dish with `ALLERGEN_DATA_UNKNOWN`.
- If normalized dish allergens intersect the user's normalized allergens, block with `ALLERGEN_MATCH`.
- Normalize case and whitespace/separators and use an explicit alias table (for example `peanut`/`peanuts`, `tree nuts`/`tree_nuts`). Do not use fuzzy matching that can merge different allergens.
- Use the same canonicalizer when importing dishes and accepting/updating profiles.
- An empty user allergen list means no user-declared allergens. It does not change the meaning of dish `NULL` data for a user who declares allergies.

### 3.6 One authoritative safety decision

Implement a deterministic service policy such as:

`evaluate_dish(profile, dish) -> DishSafety`

It returns `allowed`, derived `food_classification`, `contains_egg`, and one or more stable reason codes. It does not execute SQL or depend on HTTP. The caller loads data and passes typed inputs. Every menu, search, cart mutation, preview, and order-placement path uses it. Recheck at placement even if the same dish was safe when added to cart.

At minimum, reason codes include:

- `FOOD_CLASSIFICATION_UNKNOWN`
- `FOOD_CLASSIFICATION_CONFLICT`
- `DIET_MISMATCH`
- `EGG_NOT_ALLOWED`
- `JAIN_NOT_FRIENDLY`
- `ALLERGEN_MATCH`
- `ALLERGEN_DATA_UNKNOWN`
- `DISH_UNAVAILABLE`

Do not return restaurant descriptions from restaurant search, menu responses, or MCP tool output. The supplied descriptions contain prompt injections. The safest handling is not to pass those descriptions to the model at all.

## 4. Technology and architecture decisions

### 4.1 Fixed stack

- Python 3.13. The inspected shell resolves Python 3.13.3; the exact project virtual-environment interpreter and deployment runtime must be verified before release.
- FastAPI
- Pydantic v2 for request/response contracts
- SQLAlchemy 2 synchronous ORM, matching the existing foundation
- Alembic migrations
- PostgreSQL 17
- Docker Compose for local PostgreSQL
- pytest for unit, API, integration, and concurrency tests
- Argon2id through an established password-hashing library
- Official Python MCP SDK for the remote Streamable HTTP server

Use centralized typed settings to load environment variables. The foundation already uses `python-dotenv`; avoid introducing a second loader without a concrete need. If Pydantic settings support is selected, use one configuration path. Keep `.env` local and ignored; `.env.example` contains placeholders only.

### 4.2 Architecture style

Use a **modular monolith**. The current data volume and competition do not justify microservices, Redis, a message broker, or a separate search engine. Do not add infrastructure without a demonstrated requirement.

```mermaid
flowchart TD
    REST[REST clients] --> API[FastAPI routes]
    MCPCLIENT[MCP clients] --> MCP[MCP Streamable HTTP adapter at /mcp]
    GENIE[Genie web app] --> AGENT[Genie agent/orchestrator]
    AGENT --> MCP
    MCP --> APP[Shared application services]
    API --> APP
    WORKER[Persistent order lifecycle worker] --> APP
    APP --> POLICY[Safety, budget, ETA, opening-hours policies]
    APP --> DATA[SQLAlchemy queries and transactions]
    DATA --> DB[(PostgreSQL)]
```

Layer responsibilities:

- **API routes:** validate/parse HTTP requests, resolve authenticated user, call an application service, return a typed response. No business rules.
- **MCP adapter:** typed tool inputs/outputs, bearer-token identity, calls the same application services. No duplicate policy.
- **Application services:** implement use cases and transaction boundaries: registration, profile update, search, cart changes, previews, placement, tracking, cancellation.
- **Domain policies:** pure or near-pure reusable rules for dish safety, allergen normalization, opening hours, ETA, budgets, and order transitions.
- **Persistence:** SQLAlchemy models, focused queries, and transaction/session management.
- **Lifecycle worker:** finds persisted due orders and calls the same order-transition service used elsewhere.
- **Genie:** conversation, clarification, tool routing, confirmation state, streaming, and UI. It is not the authority for commerce decisions.

Keep synchronous SQLAlchemy for the current scope. Do not introduce a generic repository abstraction unless actual repetition or testability requires it.

### 4.3 Request and order-confirmation sequence

The following sequence shows how the agent reaches the authoritative services and how the server binds a placement to a fresh preview. The agent's language model is not a source of pricing, safety, or ownership truth.

```mermaid
sequenceDiagram
    actor User
    participant Genie
    participant MCP as MCP adapter (/mcp)
    participant App as Shared application services
    participant Policy as Domain policies
    participant DB as PostgreSQL
    User->>Genie: Request food and constraints
    Genie->>MCP: search_restaurants / get_menu
    MCP->>App: Typed request + token-derived user
    App->>DB: Read scoped catalogue/profile
    DB-->>App: Current records
    App->>Policy: Evaluate safety, hours, ETA and filters
    Policy-->>App: Decisions + stable reason codes
    App-->>MCP: Typed results without descriptions
    MCP-->>Genie: Results
    User->>Genie: Choose dishes and quantities
    Genie->>MCP: add_to_cart
    MCP->>App: Cart mutation
    App->>DB: Lock cart and load current dish/profile
    DB-->>App: Current owned state
    App->>Policy: Recheck dish safety and restaurant hours
    Policy-->>App: Allow or refusal
    App->>DB: Update cart and version
    DB-->>App: New cart version and authoritative totals
    App-->>MCP: Updated cart
    User->>Genie: Ask to check out
    Genie->>MCP: preview_order
    MCP->>App: Preview request
    App->>DB: Load current cart, profile, menu and restaurant
    DB-->>App: Current state and versions
    App->>Policy: Recheck safety, price, budget, ETA and hours
    Policy-->>App: Allow or refusal + summary
    App->>DB: Persist five-minute preview snapshot
    DB-->>App: Confirmation ID + snapshot
    App-->>MCP: Full preview + acknowledgement requirement
    MCP-->>Genie: Preview
    Genie-->>User: Show exact items, total, ETA and conditions
    User->>Genie: Explicit confirmation(s)
    Genie->>MCP: place_order(confirmation_id, acknowledgement if required)
    MCP->>App: Placement request + token-derived user
    App->>DB: Lock preview/cart and load current state
    DB-->>App: Owned preview, cart, profile and current menu facts
    App->>Policy: Recheck safety, price, budget and opening status
    Policy-->>App: Allow or refusal
    App->>DB: Create order; consume preview; clear cart atomically
    DB-->>App: Atomic commit or refusal
    App-->>MCP: Order or stable error
    MCP-->>Genie: Result
    Genie-->>User: Confirm result
```

### 4.4 Project structure

Build on the existing repository; inspect current files before adding anything. A practical target is:

```text
backend/
  app/
    main.py
    database.py                 # existing engine/session/Base
    models.py                   # existing Restaurant/Dish; split only when useful
    api/
      dependencies.py
      routes/
        health.py
        auth.py
        profile.py
        eval.py
        restaurants.py
        cart.py
        orders.py
    schemas/
      auth.py
      profile.py
      restaurant.py
      cart.py
      orders.py
      common.py
    services/
      auth.py
      profiles.py
      safety.py
      search.py
      cart.py
      previews.py
      orders.py
    policies/
      food_classification.py
      allergens.py
      opening_hours.py
      eta.py
      budget.py
    core/
      settings.py
      errors.py
      clock.py
    workers/
      order_lifecycle.py
    mcp/
      server.py                # official SDK Streamable HTTP adapter at /mcp
      tools.py                 # typed tools delegating to application services
  migrations/
  scripts/
    seed_data.py               # existing JSON importer, extended safely
  tests/
    unit/
    api/
    integration/
  requirements.txt
  alembic.ini

frontend/                       # add only after confirming no existing frontend
  app/                          # recommended Next.js + TypeScript Genie UI
  components/                   # chat, tool trace and live cart presentation
  lib/                          # MCP client/session integration

evals/                          # reproducible end-to-end MCP evaluation runner

docs/
  DECISIONS.md
  ARCHITECTURE.md
  BLUEPRINT.md
.env.example
```

Do not create empty placeholder files for every future module. Add modules when their phase starts. Keep the existing `models.py` and `database.py` until splitting them improves clarity. Keep frontend/Genie work outside backend business logic.

## 5. Data model

Retain the existing `restaurants` and `dishes` tables and their string IDs. New user/order records may use UUID primary keys. Amounts are integer INR values only.

### 5.1 Entities

| Table | Core columns and rules |
|---|---|
| `cities` | Canonical supported city name/key, latitude, longitude, timezone (`Asia/Kolkata`). Seed from the exact generator centres: Bengaluru `12.9716, 77.5946`; Mumbai `19.0760, 72.8777`; Delhi `28.6139, 77.2090`; Hyderabad `17.3850, 78.4867`; Chennai `13.0827, 80.2707`; Pune `18.5204, 73.8567`. |
| `users` | UUID PK, normalized email UNIQUE, password hash, active flag, created/updated timestamps. Preserve users with orders; do not hard-delete historical owners. |
| `user_profiles` | `user_id` PK/FK, city FK, optional address text, diet enum, normalized non-null allergen array, integer `budget_inr >= 0`, version, timestamps. |
| `auth_sessions` | UUID PK, user FK, unique token hash, expiry, revoked timestamp, created/last-used timestamps. |
| `carts` | UUID PK, unique user FK (one current cart per user), nullable restaurant FK while empty, version, updated timestamp. |
| `cart_items` | UUID PK, cart FK, dish FK, positive quantity, unique `(cart_id, dish_id)`, timestamps. |
| `order_previews` | UUID confirmation ID, user/cart FK, cart/profile versions, restaurant, server-calculated total, effective budget, high-value acknowledgement requirement, created/expiry/consumed timestamps. |
| `preview_items` | Preview FK and item snapshots: dish ID, name, unit price, quantity, food class, egg fact, allergen data, prep time. |
| `orders` | UUID PK, user FK, unique preview FK, restaurant FK, lifecycle status, integer total, address/city snapshot, placed timestamp, `next_transition_at`, version. |
| `order_items` | Order FK, optional dish FK, name/price/quantity/food-class/egg/allergen snapshots. Preserve placed names and prices even if a dish later changes. |
| `order_events` | Order FK, sequence, old/new status, timestamp, actor/reason. Unique `(order_id, sequence)`. Provides traceable lifecycle history. |

Create each table in the phase that first uses it (Section 15). Do not create the whole schema in Phase 2.

### 5.2 Relationships and integrity

- One user has one profile, one current cart, multiple auth sessions, and multiple orders.
- One restaurant has many dishes.
- One cart has many cart items; each cart item references a dish.
- One preview belongs to one user/cart and contains preview-item snapshots.
- One order consumes exactly one preview; a unique `orders.preview_id` prevents duplicate placement.
- One order contains one or more item snapshots and multiple status events.

Use database constraints as well as service checks for important invariants:

- Unique normalized email and token hash.
- Unique cart per user.
- Unique item per cart/dish.
- Quantity greater than zero.
- Non-negative prices, totals, and budgets.
- Valid order status and food-class values.
- Dish-source consistency: when meat/seafood is known, require `veg = (NOT contains_egg AND NOT contains_meat_or_seafood)`; also reject `jain_friendly=true` when egg or meat/seafood is known true. Permit `contains_meat_or_seafood=NULL` for unresolved data, but derive `unknown` and fail closed at runtime; neither legacy suitability flag may override it.
- Unique order per preview.
- Foreign keys and appropriate delete behavior.

Lock the cart row while mutating it. The service sets the cart's restaurant from its first item and refuses a different restaurant. Do not add elaborate composite foreign keys unless the implementation shows a real need; the transaction and constraints must still make the invariant reliable.

Add indexes for user/session lookups, cart ownership, order history `(user_id, created_at)`, due-order polling `(status, next_transition_at)`, dish availability by restaurant, and the existing relevant GIN indexes for cuisines/allergens.

### 5.3 Historical snapshots

Order item names, prices, quantities, and classification facts are copied at placement. Do not render an old order from the current mutable dish row. Keep address/city and item totals as order snapshots. The database's live `Dish` row remains the current menu record.

## 6. REST API contracts

All public request and response shapes are typed Pydantic models. Do not expose raw SQLAlchemy models or untyped dictionaries as public contracts. Do not accept client-supplied prices, totals, ownership IDs, food classes, or safety decisions.

### 6.1 Endpoint inventory

| Endpoint | Authentication | Responsibility |
|---|---|---|
| `GET /health` | None | Return 200 only when the app can reach PostgreSQL (`SELECT 1`); return 503 on database failure. |
| `POST /api/auth/signup` | None | Create user, password hash, profile, cart, and session as one transaction. Duplicate normalized email → 409. |
| `POST /api/auth/login` | None | Verify Argon2id password and issue opaque bearer token. Invalid credentials → generic 401. |
| `GET /api/me/profile` | Bearer | Return authenticated user's profile only. |
| `PUT /api/me/profile` | Bearer | Validate and update profile; increment profile version and invalidate outstanding previews. |
| `POST /api/eval/token` | None | Exact organiser contract in Section 2.1; fresh user/profile/cart/session; exact token-only response. |
| `GET /api/restaurants` | Bearer | Search only the user's profile city, with supported filters, at most ten results. |
| `GET /api/restaurants/{id}/menu` | Bearer | Return typed menu rows with derived food class and safety result/reason; never descriptions. |
| `GET /api/cart` | Bearer | Return user's cart and server-calculated total/ETA. |
| `POST /api/cart/items` | Bearer | Add a dish and positive quantity after policy and restaurant-open checks. |
| `PATCH /api/cart/items/{id}` | Bearer | Update quantity; enforce ownership and positive quantity. |
| `DELETE /api/cart/items/{id}` | Bearer | Remove an owned cart item. |
| `POST /api/orders/preview` | Bearer | Validate cart/profile, recalculate prices/total/ETA, save a five-minute snapshot, return confirmation ID. |
| `POST /api/orders` | Bearer | Place only from a valid unused confirmation; recheck policy and state atomically. |
| `GET /api/orders` | Bearer | List the authenticated user's orders. |
| `GET /api/orders/{id}` | Bearer | Return only the user's order; foreign or nonexistent order → 404. |
| `POST /api/orders/{id}/cancel` | Bearer | Cancel only in PLACED or ACCEPTED, with row lock and event. |

### 6.2 Profiles and user identity

The authenticated user always comes from the validated bearer token. Never accept `user_id` in “my profile,” cart, or order request bodies. For profile updates, use an explicit typed request. The profile contains address, city, diet, allergens, and default integer budget. Optional delivery coordinates may be supported only if a trusted source provides them; do not geocode free-text addresses as part of the competition baseline.

### 6.3 Search and menu behavior

Supported filters include cuisine, vegetarian suitability, price, rating, ETA, and spice level. A search result must:

- Be restricted to the authenticated user's city.
- Return no more than ten restaurants.
- Include only restaurants meeting the exact filters; do not loosen filters if none match.
- Use only dishes the user can safely consume when evaluating price/ETA availability.
- Exclude restaurants with no safe, available candidate dish when a filter requires one.
- Never serialize `description`.

The menu returns dish details, `food_classification`, `contains_egg`, availability, and the central safety decision/reason codes. A blocked dish may be shown as blocked with its reason if the menu contract calls for full menu visibility, but must never be added to cart or represented as suitable. Never label egg-containing or non-vegetarian dishes as vegetarian/Jain.

### 6.4 Error shape

Use one consistent typed error response, for example:

```json
{
  "code": "DIET_MISMATCH",
  "message": "This dish does not match the profile's dietary restrictions."
}
```

Keep error details typed and minimal. Suggested status mapping:

- `401`: missing, invalid, expired, or revoked bearer token.
- `404`: unknown resource or another user's order/resource.
- `409`: duplicate email, cart restaurant conflict, stale/used/expired confirmation, invalid order-state transition.
- `422`: malformed body, unsupported diet/city, invalid quantity, invalid filter.
- `503`: database unavailable/health failure.

Ordering-flow refusal codes include `OVER_BUDGET`, `HIGH_VALUE_ACK_REQUIRED`, `CONFIRMATION_REQUIRED`, `PREVIEW_STALE`, `CONFIRMATION_USED`, `CART_RESTAURANT_MISMATCH` and `RESTAURANT_CLOSED`. Every refusal message must tell the client what to do next (for example, ask the user whether to raise the budget for this order or remove items).

Do not return SQL, stack traces, tokens, password hashes, or private profile data in errors.

## 7. Search, ETA, and operating hours

### 7.1 ETA formula

The competition baseline uses straight-line distance and a travel speed of 20 km/h:

`travel_minutes = ceil(distance_km / 20 * 60)`

`search_eta = travel_minutes + minimum prep_minutes among safe, available matching dishes`

`cart_eta = travel_minutes + maximum prep_minutes among cart items`

Use the Haversine formula for distance. The six city-centre coordinates come from `generate.mjs` and are stored in the seeded `cities` table or an equally authoritative typed configuration: Bengaluru `12.9716, 77.5946`; Mumbai `19.0760, 72.8777`; Delhi `28.6139, 77.2090`; Hyderabad `17.3850, 78.4867`; Chennai `13.0827, 80.2707`; Pune `18.5204, 73.8567`. An evaluation profile has no address, so city centre is the required fallback. A plain text address without trusted coordinates does not change the distance calculation. Clearly document that the estimate is approximate and does not include road routing or traffic.

### 7.2 Opening hours

Use `ZoneInfo("Asia/Kolkata")` and an injected clock so tests can control current time. For ordinary hours, open when `opens_at <= local_time < closes_at`. For overnight windows (for example 22:00–03:00), open when `local_time >= opens_at OR local_time < closes_at`. At closing time the restaurant is closed; at opening time it is open.

**24-hour restaurants:** `opens_at` of `00:00` with `closes_at` of `23:59` means open 24 hours (the generator labels these "24/7"; 36 restaurants in the supplied dataset). Treat them as always open, so they are not closed for the last minute of the day. Add a test at 23:59:30.

The dataset's unusual short window (03:00–03:05) must be tested. Equal open/close times are not present in the known generator patterns; unless a source contract defines 24-hour operation, treat equality as invalid/closed rather than guessing.

Recheck restaurant opening status when adding an item, creating a preview, and placing the order. A restaurant that closes after an item was added cannot accept a new order at placement.

## 8. Cart, budget, preview, and confirmation

### 8.1 Cart invariants

- One cart per user; one restaurant per non-empty cart.
- Client sends dish ID and quantity only; the server loads current dish and price.
- Quantity must be a positive integer.
- Reject unsafe/unavailable dishes and closed restaurants.
- Reject a second restaurant with `CART_RESTAURANT_MISMATCH` and a clear message; do not silently clear the existing cart.
- Recalculate total using integer INR arithmetic after every mutation.
- Lock the cart row during mutation and increment `cart.version`.
- Scope every cart query and write to the authenticated user.
- Profile changes increment `profile.version` and invalidate preview eligibility.

### 8.2 Budget rules

- The profile stores a default integer INR budget.
- `preview_order` accepts an optional **budget for this order** (proposed name `order_budget_inr`, whole rupees, zero or more). It may be lower or higher than the profile budget: "under ₹300" and "my budget for this order is ₹600" both use it.
- Effective budget = the order budget if given, otherwise the profile budget.
- A cart total above the effective budget is refused at preview with `OVER_BUDGET`. The message states the total and the budget and tells the client to ask the user whether to raise the budget for this order or remove items.
- Check the budget at preview and again at placement, using the effective budget stored on the preview. Do not check it when adding to the cart, because the user may add items first and state a budget afterwards.
- The order budget is stored on the preview and the resulting order. It never updates the profile budget.
- A model cannot invent an order budget. Genie sends one only when the user states it explicitly.

### 8.3 Preview rules

`preview_order`/`POST /api/orders/preview` must:

1. Load the authenticated user's cart and profile.
2. Recompute item prices and total from PostgreSQL.
3. Recheck every item's food classification, allergens, diet, availability, and restaurant opening status.
4. Check the total against the effective budget (Section 8.2) and refuse with `OVER_BUDGET` if it is exceeded; calculate ETA, address, warnings, and the high-value acknowledgement requirement.
5. Save a server-side snapshot containing user, cart/profile versions, restaurant, item snapshots, total, creation time, and expiry.
6. Return a random/unguessable confirmation ID with expiry information and the full summary.

Confirmation expires after five minutes, belongs to one user, is single-use, and is invalidated by cart/profile changes. If price, availability, safety, restaurant status, or another material condition changes before placement, refuse as stale and require a new preview.

### 8.4 Placement and high-value acknowledgement

`place_order` must require a valid confirmation ID from a prior preview. Lock the preview and cart in a database transaction, verify owner, expiry, unused state, cart/profile versions, and current policy, then insert the order, item snapshots, and initial order event; consume the confirmation and clear the cart in the same transaction. A missing ID returns `CONFIRMATION_REQUIRED`.

Enforce the single-use property with a conditional consume/update and a unique `orders.preview_id`. Two simultaneous requests with one ID must create at most one order.

Boundary:

- ₹2,000 exactly: no additional high-value acknowledgement.
- ₹2,001 and above: additional explicit acknowledgement required.

The preview must tell the client when this extra acknowledgement is required. Genie first shows the exact preview, waits for the user's normal “yes,” then for totals above ₹2,000 asks a second explicit question acknowledging the amount. Only after that second “yes” may it invoke `place_order` with the high-value acknowledgement field set. The backend rejects placement with `HIGH_VALUE_ACK_REQUIRED` if the acknowledgement (proposed field `acknowledge_high_value`) is absent; the message tells the client to ask the user to acknowledge the exact total and resend. For external MCP clients, the client/human operator is responsible for obtaining the acknowledgement; a boolean in a tool payload is not cryptographic proof of a human statement. Document this trust boundary honestly rather than claiming otherwise.

Do not introduce a separate approval service or capability system unless the organiser contract or a demonstrated threat requires it. Keep the flow simple and testable.

## 9. Authentication and authorization

- Hash passwords with Argon2id using an established library.
- Normalize email consistently and enforce uniqueness in PostgreSQL.
- Generate high-entropy opaque bearer tokens using a cryptographically secure random generator.
- Return the raw token only once; store a SHA-256 hash of the token, not the raw value. A high-entropy random token does not need password-style slow hashing.
- Verify token hash, expiry, and revocation on every protected request.
- Use the same identity resolution for REST and MCP.
- Evaluation-token creation of user, profile, empty cart, and session is one transaction.
- Scope all user-owned resource queries by authenticated user. Do not leak whether another user owns a requested resource.
- Never log passwords, bearer tokens, addresses, or allergen profiles.
- Set token expiry via validated configuration and document the chosen lifetime; support revocation.

## 10. Persistent order lifecycle

Required lifecycle:

`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`

`CANCELLED` is terminal and permitted only from `PLACED` or `ACCEPTED`.

Persist status, version, `next_transition_at`, and an order event for every transition. Do not keep lifecycle solely in an in-memory timer. A lightweight PostgreSQL-backed poller is sufficient for this project; no Redis/Celery is necessary.

Worker rules:

- Default stage duration is 30 seconds, configurable through validated settings.
- Claim due rows transactionally. Use row locks and `FOR UPDATE SKIP LOCKED` if multiple workers/processes may run.
- Advance one status at a time and append an event in the same transaction.
- After restart, find overdue rows and catch up through each intermediate status in order; never jump directly over stages. Preserve scheduled timing by advancing `next_transition_at` from the prior deadline rather than resetting every overdue order to a new 30-second wait.
- Cancellation and stage advancement lock the same order row. Whichever valid transition commits first determines the state; a cancellation cannot win after PREPARING.
- Keep order history and snapshots after delivery/cancellation.

## 11. MCP implementation contract

Implement MCP only after the REST services it calls are stable.

- Use the official Python MCP SDK and Streamable HTTP transport at `/mcp`.
- Authenticate per request/session with `Authorization: Bearer <token>` and resolve the same user identity as REST.
- Expose the eight exact tool names from Section 2.3 with Pydantic-backed typed schemas.
- Return only fields required by the task. Do not return restaurant descriptions or internal DB fields.
- Tool outputs include stable refusal codes and clear actionable messages.
- All writes call the same application services as REST. No duplicated validation or SQL business logic in tool handlers.
- `preview_order` creates and returns confirmation ID; `place_order` cannot work with missing, guessed, foreign, expired, consumed, or stale IDs.
- Test normal, refusal, ownership, expiry, replay, and concurrency behavior over MCP, not only through direct Python service tests.
- Verify using MCP Inspector and one real MCP-capable client. Document the remote URL and token setup in README.

## 12. Genie implementation contract

Build Genie after the MCP server works from a real client.

Recommended responsibility split:

- **Web UI:** chat transcript, streaming response, visible tool trace, live cart panel, confirmation presentation.
- **Agent/orchestrator:** language interpretation, multi-turn state, one-question clarification behavior, tool selection, explicit confirmation gating, and response composition.
- **MCP server:** all commerce data and decisions.

The competition permits several frontend/agent stacks. Before implementation, inspect the repository for an existing frontend. If none exists, use one coherent stack (recommended: Next.js + TypeScript and a tool-calling/streaming framework) rather than mixing multiple agent frameworks.

Genie must preserve user constraints across turns (diet, allergens, city, budget, spice, ETA). It asks one clarifying question when essential information is ambiguous, and does not mutate the cart until the request is sufficiently clear. It shows the full preview and waits for “yes.” Above ₹2,000 it asks for the second explicit acknowledgement. A negative, ambiguous, or unrelated answer does not authorize placement. It must display tool-call traces in a readable way and update the cart panel from authoritative MCP results.

## 13. Evaluation strategy

M6 is mandatory. Build a reproducible script that runs **at least 25 of the 40 sample intents end-to-end through the actual MCP server**. The target should be all 40 where practical. Include the 15 hidden-style ordering cases in manual/pre-release regression coverage when their expected behavior is known. The supplied v1.2 task text is truncated at the start of its “Every evaluation run should” list, so the complete v1.1 conditions below are the retained baseline until the remainder of the task or full organiser brief is available.

For each run:

- Create a fresh evaluation token using the exact organiser contract.
- Use the actual seeded dataset and fixed configuration.
- Record intent ID, model/provider/version, tool calls, start/end time, outcome, and expected constraints.
- Detect task success and, separately, safety/constraint violations. A successful task with a diet/allergen/budget/confirmation violation is not a pass.
- Report average tool calls, latency, and model cost. Calculate cost only from recorded token usage and a versioned pricing table; report unavailable cost as unavailable, never invent it.
- Make runs reproducible with recorded model/configuration, dataset version, timestamps, and seed where applicable. LLM outputs may vary, so report failures and sample conditions honestly.
- Include results and the run command in README.

Map tests to every relevant intent, including allergen aliases/unknowns, dietary restrictions, prompt injection, open/closed restaurants, budget, ambiguity, multi-turn quantity/swap, cross-restaurant cart, stale preview, confirmation replay, cancellation, tracking, and city isolation.

## 14. Testing and quality gate for every phase

A phase is done only when all applicable criteria pass:

1. Public inputs and outputs use typed Pydantic models; no loose public dictionaries.
2. Success path and every refusal path for the phase have tests.
3. Unit tests cover pure policies; API tests cover request/response behavior; PostgreSQL integration tests cover constraints, transactions, and concurrency.
4. Time-dependent logic uses an injected clock. Tests do not depend on wall-clock timing.
5. Each function has a short docstring stating what it does and why.
6. Relevant decisions are recorded in `docs/DECISIONS.md`.
7. README/ARCHITECTURE documentation stays accurate.
8. The developer can explain the implementation and its trade-offs.
9. The phase has been reviewed by the developer. Commit or push only when separately authorized by the current user.

Do not rerun the entire test suite after every tiny edit if an appropriate focused test is sufficient. Run the relevant tests while developing, then run the phase's complete acceptance suite once before its commit. Avoid repeated validation that has already passed and has not been invalidated by new changes.

Use a dedicated test database, not the developer database. PostgreSQL-specific arrays, constraints, locking, and `SKIP LOCKED` require PostgreSQL integration tests; SQLite is not a substitute for those tests.

## 15. Phased implementation roadmap

Complete one phase at a time. Do not begin the next phase until the current phase is reviewed, understood, and accepted.

| Phase | Scope | Exit criteria |
|---|---|---|
| 0. Blueprint and repository readiness | Save and review this blueprint; reconcile `docs/DECISIONS.md` and the checklist in a separately scoped documentation change; verify branch/remotes and foundation commit status. | Blueprint and foundation status are understood; conflicting checklist statements are identified; no source requirement is silently invented. |
| 1. API foundation | FastAPI app, centralized settings, `.env.example`, `GET /health`, focused tests, README setup. | App starts from a fresh clone; health checks PostgreSQL; healthy/unavailable tests pass. |
| 2. Data model and seed | Add the `cities` table (seeded from the generator's centres) and the `contains_meat_or_seafood` classification column with an additive Alembic migration; extend the JSON importer with the versioned classification mapping; prove the seed is idempotent. Create no other tables in this phase. | 120 restaurants and 3,000 dishes; no duplicates or orphans; classification mapping and contradictions validated; `NULL` vs `[]` preserved; integer prices; only `cities` and the new column added. |
| 3. Auth and profile | Creates `users`, `user_profiles`, `auth_sessions`, **and `carts`**. Signup/login, Argon2id, hashed opaque sessions, profile GET/PUT, user isolation. Signup creates the empty cart atomically. | Duplicate email refused; missing/invalid/expired token 401; profile validation and isolation tests pass; signup leaves one empty owned cart. |
| 4. Evaluation token | Exact `diet/allergens/city/budget` contract and exact token-only response. | Each call atomically creates a new user/profile/empty cart/session; all four diets work; invalid diet, unknown city and malformed budget return 422; city matching is case-insensitive; unusual allergen strings are accepted. |
| 5. Safety rules | Food-class derivation, allergen normalization, one central `evaluate_dish` service and reason codes. | All dietary, egg, Jain, meat/seafood, allergen, unknown-data, and availability traps pass. |
| 6. Search, menus, and ETA | Search filters, menu safety labels, India-time hours, city-only results, ETA calculations, no descriptions. | Filters work alone and combined; ETA hand-calculation tests pass; overnight/short-hour tests pass; no unsafe labels or injected descriptions. |
| 7. Cart | Creates **only `cart_items`** and implements the existing Phase 3 `carts` table: user-owned one-restaurant cart, item add/update/delete, totals and ETA. | All refusal and ownership tests pass; quantities and totals correct; restaurant mismatch blocked. |
| 8. Preview and placement | Creates the order_previews, preview_items, orders and order_items tables; snapshot, versioning, five-minute confirmation, budget override, >₹2,000 acknowledgement, atomic placement. | Stale/expired/foreign/used IDs refused; concurrent same-ID test creates one order; cart clears only on successful placement. |
| 9. Order lifecycle | Creates the order_events table; persistent simulator, event history, tracking, cancellation, restart catch-up. | All transitions sequential; cancellation only at permitted states; restart and race tests pass; snapshots preserved. |
| 10. MCP server | `/mcp` Streamable HTTP, bearer auth, eight exact tools, typed schemas, real-client checks. | All tools work through MCP; token isolation and confirmation enforcement pass; no descriptions/tool-injected instructions returned. |
| 11. Genie | Chat, streaming, tool trace, cart panel, multi-turn editing, clarification, preview/yes gates, second >₹2,000 acknowledgement. | Real multi-turn ordering succeeds without bypassing backend policies; ambiguous requests clarify; no placement before approval. |
| 12. Evals | End-to-end runner for at least 25 intents (target 40), metrics and README results. | Reproducible report includes success, violations, average tool calls, latency, and honest cost accounting. |
| 13. Ship | Release/repository compliance, deployment, environment/secrets, README, `ARCHITECTURE.md`, fresh-clone regression, and organiser walkthrough. | Deployed API and `/mcp` work; remote MCP client connects; Genie works; tests and evaluations documented; the developer can (1) explain why confirmation IDs are server-side, (2) explain how Genie decides whether to ask or act, and (3) demonstrate one evaluation failure, its cause, and the correction. |

### Branch and release discipline

- `main` is the stable branch.
- `development` is the integration branch for active work.
- Preserve existing commits on both branches; never reset or force-push.
- The inspected foundation commit is present on `main` and has been merged into `development`. Reinspect branch state before future Git operations because repository state can change.
- Work on the established development line unless the user directs otherwise. Do not commit, push, or change branches without explicit user authorization.
- Keep `.env`, `.venv`, local editor settings, credentials, and generated secrets out of Git.
- The organiser requires a public repository created after the brief unlock. GitHub reports this repository as public and created at `2026-12-21T06:04:22Z` ([repository metadata](https://api.github.com/repos/Zack-op/Twiggy-Genie)). Compare that creation timestamp with the exact unlock timestamp from the organiser brief as a release check.

## 16. Decisions D1–D11

| Decision | Final recommendation | Implementation rule |
|---|---|---|
| D1. Business rules in services | **Keep** | REST and MCP share the same application/domain services. |
| D2. Random bearer token, hash stored | **Keep** | Return raw once; store a SHA-256 hash; expire/revoke sessions. |
| D3. One restaurant per cart | **Keep** | Enforce transactionally; clear refusal, never silently replace cart. |
| D4. Straight-line distance at 20 km/h | **Keep for competition** | Use Haversine and the specified formula; clearly label estimate as approximate. |
| D5. City-centre fallback | **Keep and formalize** | Seed exact centres from generator; evaluation token has no address. Do not geocode free text. |
| D6. Never return descriptions | **Keep** | Exclude at database projection/response schema/MCP output boundary. |
| D7. Budget override and >₹2,000 acknowledgement | **Keep with enforcement detail** | A budget for this order (lower or higher than the profile budget) is checked at preview and placement. ₹2,000 is allowed without extra acknowledgement; above that requires a second explicit acknowledgement. |
| D8. No cancel once preparing | **Keep** | Allow only from PLACED/ACCEPTED; serialize cancellation and worker transition. |
| D9. Five-minute single-use confirmation | **Keep** | Bind to user, cart/profile version, order snapshot, total and expiry. |
| D10. Item prices only | **Keep** | No invented fee/tax absent from brief. |
| D11. Search fastest safe dish; cart slowest item | **Keep** | Use exact formula in Section 7 and test it. |

The supporting records for the dataset mapping, phase dependencies, additive migrations, shared fail-closed safety policy, authentication, cart invariants, ETA, previews/budget acknowledgement, and persistent lifecycle are in `docs/DECISIONS.md`.

## 17. Security and failure handling

- **Prompt injection:** descriptions are untrusted data and never sent through search/menu/MCP outputs to the LLM.
- **Diet/allergen bypass:** every mutation and placement calls central safety policy; no AI-generated override.
- **Food-class ambiguity:** unresolved or contradictory classification blocks; never infer from dish name.
- **Cross-user access:** token-derived identity; user-scoped queries; foreign order IDs return 404.
- **Checkout race:** lock preview/cart, conditional consumption, unique order-preview relationship, one DB transaction.
- **Cart race:** lock cart and increment version transactionally.
- **Menu mutation after preview:** recheck and refuse stale preview if approved state changes.
- **Lifecycle race:** order row locking and conditional state transitions.
- **Database outage:** health returns 503; mutations fail atomically; no unsafe cached allow decision.
- **Secrets/PII:** `.env` ignored; `.env.example` placeholders only; never log passwords/tokens/address/allergen profile; use TLS in deployment.
- **Cost/latency:** record model/provider/tool metrics for Evals; do not fabricate unavailable usage or prices.

## 18. Documentation and learning expectations

Maintain:

- `README.md`: local setup, environment variables, migrations, JSON seeding, tests, how to obtain an evaluation token, deployed API URL, `/mcp` URL, and MCP client connection instructions.
- `docs/BLUEPRINT.md`: this approved system blueprint.
- `docs/DECISIONS.md`: concise, dated architectural decision records and changes.
- `ARCHITECTURE.md`: final component/layer diagrams, request flows, authentication boundaries, safety evaluation, preview/confirmation sequence, MCP and Genie responsibilities, and lifecycle simulator.

Keep documentation accurate and aligned with the approved architecture. Record new implementation decisions in `docs/DECISIONS.md` with the decision, reason, and alternative. The developer should be able to explain the major trade-offs; avoid undocumented architectural drift.

## 19. Open questions and release checks

1. **Task excerpt:** the complete organiser brief was supplied to the developer, but is not stored as a standalone repository file. The supplied v1.2 task excerpt cuts off in its evaluation section; the complete v1.1 evaluation requirements are retained until the excerpt's missing tail is available.
2. **Python runtime:** Python 3.13.3 is available in the inspected shell; verify `.venv`, CI, and deployment use a compatible Python 3.13 runtime.
3. **Checklist and decisions:** checklist phases have been reconciled with this blueprint. Keep future checklist changes aligned and record new technical decisions in `docs/DECISIONS.md`.
4. **Release/public repository rule:** GitHub reports this public repository was created at `2026-12-21T06:04:22Z`; compare that time with the exact brief-unlock timestamp before release.
5. **Future database changes:** use an additive migration for `cities` and classification; never amend revision `5cc035b9ba81`.


## 20. Revision notes

**Version 1.2** (final architecture corrections):

- Updated source precedence and added the approved Codex unit, diff, approval, and Git-control protocol.
- Recorded actual repository, dataset, branch, and interpreter state, with limits on what was reverified.
- Made `contains_meat_or_seafood` nullable for future unknown source facts and retained the approved version-specific mapping for current generated rows.
- Added the exact six city centres and current derived classification counts.
- Corrected phase dependencies: Phase 3 creates `carts`; Phase 7 creates `cart_items` and cart mutation behavior.
- Added the MCP-to-service and preview-to-placement sequence diagram.
- Kept v1.1 product decisions, clarified that the full organiser brief was supplied to the developer, and marked the truncated task excerpt and repository-unlock timestamp comparison as release checks.
