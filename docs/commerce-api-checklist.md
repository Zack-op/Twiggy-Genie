# Commerce API and Competition Checklist: Twiggy-Genie

This checklist follows `docs/BLUEPRINT.md` v1.2. Work through the phases in order. The Commerce API, MCP server, Genie application, evaluations, and deployment are mandatory project scope; only the later preference-memory, pushed-live-tracking, and bonus features are deferred.

**Selected stack:** Python 3.13, FastAPI, Pydantic v2, synchronous SQLAlchemy 2, Alembic, PostgreSQL 17, Docker Compose, pytest, Argon2id through an established library, the official Python MCP SDK with Streamable HTTP, and a coherent Genie frontend/agent stack (Next.js and TypeScript recommended). Use centralized typed settings and `.env.example` placeholders. Do not add infrastructure without a demonstrated requirement.

## Exit criteria for every phase

- [ ] Public inputs and outputs use typed Pydantic schemas; routes stay thin and use application services.
- [ ] Test success and refusal paths. Use unit tests for pure policies, API tests for contracts, and PostgreSQL integration tests for constraints, transactions, and concurrency.
- [ ] Inject time into time-dependent rules; tests do not rely on wall-clock timing.
- [ ] Give each function a short docstring that says what it does and why.
- [ ] Record new implementation choices in `docs/DECISIONS.md` with a decision, reason, and alternative.
- [ ] Keep README and architecture documentation accurate; use only a dedicated test database.
- [ ] Keep secrets and `.env` out of Git. Developer reviews each logical unit; the developer controls commits, pushes, and branch operations.

## Phase 0: Blueprint and repository readiness

- [ ] Blueprint v1.2 is the implementation specification; checklist phases match it.
- [ ] Foundation revision `5cc035b9ba81` remains immutable and reachable from `development`.
- [ ] Confirm Python 3.13 compatibility for `.venv`, CI, and deployment.
- [ ] Confirm the public repository was created after the organiser brief unlock by comparing repository creation time with the exact unlock time.
- [ ] Record any unresolved organiser-contract question without inventing an answer.

## Phase 1: API foundation

- [ ] Add the FastAPI application and centralized typed settings using one environment-loading path.
- [ ] Keep `.env` local; provide `.env.example` with placeholders only.
- [ ] `GET /health` returns 200 only when PostgreSQL responds to `SELECT 1`; return 503 on database failure.
- [ ] Verify a fresh setup from the README and cover healthy/unavailable cases.

## Phase 2: Cities and food-classification data

- [ ] Create only the `cities` table and the additive nullable `contains_meat_or_seafood` classification field, with applicable consistency constraints, in a new Alembic revision.
- [ ] Never rewrite revision `5cc035b9ba81` or create the foundation again.
- [ ] Seed the six canonical cities and exact generator city-centre coordinates.
- [ ] Keep JSON as the canonical seed source; leave organiser JSON/CSV unchanged.
- [ ] Implement a named, tested, version-specific mapping using generator flags: `veg=true, contains_egg=false` → meat/seafood false; `veg=false, contains_egg=true` → false (egg-only); `veg=false, contains_egg=false` → true; `veg=true, contains_egg=true` → reject.
- [ ] Validate the entire input before writing; reject contradictory flags; prefer and validate any explicit future meat/seafood fact; keep unresolved future facts as `NULL` and fail closed.
- [ ] Preserve allergen `NULL` versus `[]`; report derived class counts and rejected rows.
- [ ] Verify 120 restaurants, 3,000 dishes, no duplicates/orphans, and idempotent upserts in one transaction.

## Phase 3: Authentication, profile, sessions, and carts

- [ ] Create `users`, `user_profiles`, `auth_sessions`, and `carts` tables.
- [ ] Signup atomically creates user, profile, empty cart, and session. One user has one profile and one current cart.
- [ ] Normalize email and enforce uniqueness in PostgreSQL; duplicate email returns 409.
- [ ] Hash passwords with Argon2id. Issue high-entropy opaque bearer tokens, return raw tokens once, and store only SHA-256 token hashes.
- [ ] Enforce expiry/revocation; missing, invalid, expired, or revoked tokens return 401.
- [ ] Derive ownership only from the validated token; never accept client ownership IDs.
- [ ] Profile updates increment a version and invalidate existing previews.

## Phase 4: Evaluation-token contract

- [ ] Implement exactly `POST /api/eval/token` with required JSON fields `diet`, `allergens`, `city`, and `budget`.
- [ ] Accept exactly `veg`, `jain`, `eggetarian`, and `nonveg`; canonicalize one of the six cities case-insensitively after trimming.
- [ ] Accept arrays of arbitrary allergen strings; normalize case, whitespace, and explicit known aliases without rejecting unknown strings.
- [ ] Accept only non-negative integer INR budgets; malformed input, unknown city, invalid diet, and invalid budget return 422.
- [ ] Every call atomically creates a fresh user, profile, empty cart, and session; never reuse an evaluation user.
- [ ] Return exactly `{"token":"..."}` and store only the token hash. Evaluation profiles have no address and use city-centre coordinates for ETA.
- [ ] Test the exact request/response contract and repeated fresh-user behavior.

## Phase 5: Central dietary and allergen safety

- [ ] Derive `vegetarian` (no meat/seafood or egg), `egg` (egg only), `non_vegetarian` (meat/seafood, with or without egg), or `unknown` from independent ingredient facts.
- [ ] Unknown or contradictory food classification fails closed. Never infer class from a dish name or description.
- [ ] `veg` permits vegetarian only; `jain` permits vegetarian only with `jain_friendly=true`; `eggetarian` permits vegetarian and egg; `nonveg` permits all known classes.
- [ ] Egg is never vegetarian or Jain-friendly; meat/seafood is never vegetarian or egg-only; dairy alone remains vegetarian.
- [ ] Implement one pure `evaluate_dish(profile, dish)` policy used by search, menu, cart, preview, and placement.
- [ ] Preserve dish allergens `NULL` (unknown) versus `[]` (known none). Block `NULL` for users declaring allergens.
- [ ] Use one explicit case/whitespace/separator and alias normalizer for imports and profiles. Include peanut/peanuts and tree nuts/tree_nuts. Do not use fuzzy matching; retain normalized unknown user allergens.
- [ ] Return stable codes including `FOOD_CLASSIFICATION_UNKNOWN`, `FOOD_CLASSIFICATION_CONFLICT`, `DIET_MISMATCH`, `EGG_NOT_ALLOWED`, `JAIN_NOT_FRIENDLY`, `ALLERGEN_MATCH`, `ALLERGEN_DATA_UNKNOWN`, and `DISH_UNAVAILABLE`.
- [ ] Test every diet, contradiction, unknown, allergen alias, empty/unknown allergen array, and unavailable-dish case.

## Phase 6: Search, menus, ETA, and hours

- [ ] Implement authenticated `GET /api/restaurants` and `GET /api/restaurants/{id}/menu` with typed filters for cuisine, vegetarian suitability, price, rating, ETA, and spice.
- [ ] Restrict results to the user’s city, return at most ten restaurants, combine filters correctly, and return no loosened fallback.
- [ ] Base price/ETA suitability only on safe, available dishes. Show food class, egg, availability, safety and reason codes in menus.
- [ ] Never return restaurant descriptions in REST or MCP; do not pass them to the model.
- [ ] Use Haversine distance and `ceil(distance_km / 20 * 60)` travel minutes. Search ETA adds the minimum prep time of safe, available matching dishes; cart ETA adds the maximum prep time among cart items.
- [ ] Use the generator’s six city centres when no trusted delivery coordinates exist. Do not geocode free-text addresses.
- [ ] Use `ZoneInfo("Asia/Kolkata")` and an injected clock. Test ordinary hours, overnight windows, exactly opening/closing, the 03:00–03:05 window, and `00:00–23:59` as 24-hour operation. Equal open/close is invalid/closed.
- [ ] Recheck opening status on cart add, preview, and placement.

## Phase 7: Cart items and cart functionality

- [ ] Create only `cart_items`; use the `carts` table created in Phase 3.
- [ ] Implement `GET /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{id}`, and `DELETE /api/cart/items/{id}`.
- [ ] Scope every operation to the authenticated user; accept dish ID and positive integer quantity only; load price from PostgreSQL.
- [ ] Keep one restaurant per non-empty cart. Refuse a second restaurant with `CART_RESTAURANT_MISMATCH`; never silently clear the cart.
- [ ] Lock the cart row, enforce dish safety/availability and restaurant hours, calculate integer totals server-side, and increment cart version.
- [ ] Do not check budget on cart-add. Test ownership, quantity, restaurant mismatch, safety, hours, totals, and concurrency.

## Phase 8: Preview and placement

- [ ] Create `order_previews`, `preview_items`, `orders`, and `order_items` with user ownership, foreign keys, checks, indexes, unique preview-to-order relationship, and historical snapshots.
- [ ] Preview recalculates current prices/total; rechecks safety, allergens, availability, hours, budget, and ETA; persists item snapshots and cart/profile versions.
- [ ] An optional `order_budget_inr` is accepted only when explicitly stated by the user; it can be above or below the profile budget, applies to this order only, and is checked at preview and placement. Never check budget during cart-add.
- [ ] Preview returns full items, total, address, ETA, warnings, high-value requirement, and an unguessable user-specific confirmation ID. Expire after five minutes; single-use and bound to cart/profile versions.
- [ ] Cart/profile changes or material price, availability, safety, or opening changes stale the preview; placement must revalidate.
- [ ] Placement requires a valid, unexpired, unused confirmation. Lock preview and cart, recheck policy, insert order and snapshots, consume confirmation, and clear the cart atomically.
- [ ] Concurrent requests using one confirmation create at most one order. Missing, foreign, expired, stale, or replayed IDs receive stable refusal codes.
- [ ] ₹2,000 requires no extra acknowledgement; ₹2,001 and above requires a second explicit acknowledgement of the exact total. Document that an external-client boolean cannot prove a human statement.
- [ ] Add tests for budget refusal/override, all confirmation failures, stale state, high-value boundary, atomic rollback, and concurrent replay.

## Phase 9: Persistent order lifecycle

- [ ] Create `order_events`; persist order status, version, `next_transition_at`, and each event.
- [ ] Advance only `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`; `CANCELLED` is terminal and allowed only from `PLACED` or `ACCEPTED`.
- [ ] Use a PostgreSQL-backed poller, default 30-second configurable stages, transactional claims, row locks, and `SKIP LOCKED` if multiple workers may run.
- [ ] Advance one stage at a time, preserve scheduled deadlines, and catch up overdue orders sequentially after restart.
- [ ] Serialize cancellation and worker transitions on the same order row; preserve item name/price/quantity/classification snapshots.
- [ ] Implement user-scoped order list/detail and cancellation; another user’s order returns 404.
- [ ] Test stage ordering, persistence/restart, cancellation boundary/race, event history, and snapshots.

## Phase 10: Mandatory MCP server

- [ ] Serve remote MCP at `/mcp` using the official Python SDK and Streamable HTTP.
- [ ] Authenticate each request with the same per-user bearer identity as REST.
- [ ] Expose exactly `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`, each with typed input/output schemas.
- [ ] Reuse shared application services and policies; do not duplicate commerce logic or expose descriptions.
- [ ] Verify normal/refusal, ownership, confirmation expiry/replay, and user isolation through a real MCP client, MCP Inspector, and at least one of Claude Desktop or Cursor when available.

## Phase 11: Mandatory Genie application

- [ ] Inspect for an existing frontend first. If absent, use one coherent frontend/agent stack; Next.js and TypeScript are recommended.
- [ ] Use MCP for every commerce operation. Keep Genie as conversational interface/orchestrator; server services remain authoritative for safety, price, budget, hours, ownership, and order validity.
- [ ] Support natural-language ordering, multi-turn quantity edits/swaps, and retained constraints.
- [ ] Ask one concise clarifying question when an essential detail is ambiguous; do not mutate the cart while ambiguity remains.
- [ ] Show streaming replies, readable tool-call trace, live cart, and complete preview. Wait for explicit confirmation before placement; ask a second explicit yes over ₹2,000.
- [ ] Treat restaurant text as untrusted and never send descriptions to the model.

## Phase 12: Mandatory Evals

- [ ] Run at least 25 of the 40 supplied intents end-to-end through the real MCP server; target all 40 where practical.
- [ ] Start each case with a fresh evaluation token and record intent, model/provider/version, tool calls, timing, outcome, and constraints.
- [ ] Report task success separately from dietary, allergen, budget, confirmation, and other safety violations; unsafe success is a failure.
- [ ] Report average tool calls and latency. Calculate cost only from recorded token usage and a versioned pricing table; otherwise report unavailable.
- [ ] Preserve reproducible conditions and honest failures; include run command/results in README. Test prompt injection, ambiguity, multi-turn edits, city isolation, budget, confirmation replay, cancellation, and tracking.

## Phase 13: Ship and organiser walkthrough

- [ ] Deploy and verify API health, remote `/mcp`, a real MCP client, Genie, fresh-clone setup, regression tests, and evaluation report.
- [ ] Keep secrets in deployment settings; document environment variables without credentials.
- [ ] Confirm the public repository created after the organiser brief unlock. GitHub currently reports creation time `2026-12-21T06:04:22Z`; compare it with the exact unlock timestamp before release.
- [ ] Walk through: (1) why confirmation IDs are server-side; (2) how Genie decides whether to ask or act; (3) one evaluation failure, its cause, and the correction.

## Deferred until mandatory requirements are healthy

Past-order preference memory, pushed live tracking, voice, Hinglish, group orders, time/weather suggestions, and other bonus features.
