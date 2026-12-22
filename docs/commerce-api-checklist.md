# Commerce API checklist: Twiggy-Genie

Stack: Python 3.11, FastAPI, Pydantic, SQLAlchemy, Alembic, PostgreSQL (Docker locally), pytest.
The sections are in build order.

## Done means (applies to every section)

- [ ] Requests and responses are typed Pydantic models, with no loose dicts
- [ ] Tests cover the success case and each refusal, and all pass
- [ ] Each function has a short docstring saying what it does and why
- [ ] New decisions are added to `docs/DECISIONS.md`
- [ ] I can explain the code myself
- [ ] Committed and pushed, with no secrets

## 1. Foundation

**How it works:** A FastAPI app reads settings from `.env` and connects to Postgres. Business rules live in a service layer, routes stay thin.

- [ ] `GET /health` returns 200 and confirms the database connection
- [ ] `.env.example` lists every setting
- [ ] A fresh clone runs by following the README

## 2. Data model and seed

**How it works:** Tables for users, restaurants, dishes, carts, previews and orders. A script loads the organisers' dataset.

- [ ] Database holds 120 restaurants and 3,000 dishes
- [ ] Running the seed twice creates no duplicates
- [ ] Allergens and diet flags are stored in one consistent form
- [ ] Money is stored as integers, never floats
- [ ] Seeded from the JSON files, never CSV (CSV makes unknown allergens look like none)

## 3. Auth and profile

**How it works:** `POST /api/auth/signup`, `POST /api/auth/login`, `GET` and `PUT /api/me/profile`. Profile holds address, city, diet, allergens and budget.

- [ ] Passwords are hashed with Argon2 using an existing library
- [ ] Missing or invalid token returns 401
- [ ] Duplicate email is refused
- [ ] Diet accepts only `veg`, `jain`, `eggetarian`, `nonveg`

## 4. Eval token

**How it works:** `POST /api/eval/token` takes a profile, creates a fresh user and returns `{"token": "..."}`.

- [ ] Path and field names match the brief exactly
- [ ] Every call creates a new user with an empty cart
- [ ] The token works on all protected endpoints
- [ ] Invalid diet or unknown city returns 422

## 5. Safety rules

**How it works:** One function answers "may this user have this dish?". Menu, search, cart, preview and order placement all use it.

- [ ] A dish with the user's allergen is always blocked
- [ ] Veg = veg with no egg; Jain = `jain_friendly`; eggetarian = veg or egg; nonveg = all
- [ ] Unavailable dishes are blocked
- [ ] "Peanut", "peanuts" and "PEANUT" all match
- [ ] A dish with missing allergen data is blocked for users with allergies
- [ ] Each block returns a reason code

## 6. Search, menus and ETA

**How it works:** `GET /api/restaurants` filters by cuisine, veg, price, rating, ETA and spice. `GET /api/restaurants/{id}/menu` lists dishes. ETA = prep time + travel time.

- [ ] Each filter works alone and combined
- [ ] ETA matches a hand-calculated example
- [ ] Results come from the user's city only, 10 at most
- [ ] Price filter counts only dishes the user can safely eat
- [ ] Menu marks each dish safe or blocked, with the reason
- [ ] Open or closed status uses India time, including overnight hours (22:00 to 03:00)
- [ ] Tests can set the current time
- [ ] No match returns an empty list, never a looser result
- [ ] Restaurant descriptions are never returned

## 7. Cart

**How it works:** `GET /api/cart`, `POST /api/cart/items`, `PATCH` and `DELETE /api/cart/items/{id}`.

- [ ] Total is correct after every change
- [ ] Blocked dishes and closed restaurants are refused
- [ ] A dish from a second restaurant is refused with a clear message
- [ ] Zero or negative quantity is refused when adding
- [ ] One user cannot read or change another's cart

## 8. Preview and place order

**How it works:** `POST /api/orders/preview` returns a summary and confirmation id. `POST /api/orders` places the order with that id.

- [ ] Preview shows items, total, ETA, address and warnings
- [ ] No order is possible without a valid confirmation id
- [ ] Expired, used, someone else's, or changed-cart ids are refused
- [ ] Two simultaneous requests with one id create one order
- [ ] Safety rules and open status are checked again at placement
- [ ] ₹2,001 needs an extra acknowledgement, ₹2,000 does not
- [ ] A total above the budget is blocked, unless a higher budget is stated for this order
- [ ] Cart is cleared after success

## 9. Lifecycle, tracking and cancel

**How it works:** A background simulator moves orders PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. Endpoints: `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`.

- [ ] Status moves one step at a time, never backwards
- [ ] Stage duration is configurable (default 30 seconds)
- [ ] Orders continue after a server restart
- [ ] Cancel works only in PLACED or ACCEPTED, and sets CANCELLED
- [ ] A cancelled order never advances
- [ ] An order keeps the names and prices it was placed with
- [ ] Another user's order returns 404

## 10. Ship

- [ ] All tests pass from a fresh clone
- [ ] Deployed, and `/health` returns 200
- [ ] README covers setup and how to get a test token
- [ ] ARCHITECTURE.md explains the layers and confirmation flow

## Decisions to challenge

| # | Decision | Why | Cost |
|---|---|---|---|
| D1 | Rules live in the service layer | Hidden tests use MCP, not Genie | More structure up front |
| D2 | Random tokens, only the hash stored | Simple to revoke | Database lookup on each request |
| D3 | One restaurant per cart | One ETA, clear totals | No mixed orders |
| D4 | Straight-line distance at 20 km/h | No map service needed | Real roads are longer |
| D5 | Location defaults to the city centre listed in `generate.mjs` | Eval profiles have no address | ETA is approximate |
| D6 | Descriptions are never returned | Blocks injected text on this route | The agent can't use them |
| D7 | Over budget is blocked unless restated; over ₹2,000 needs acknowledgement | Matches intents 15 to 17 | A model could set either value itself |
| D8 | No cancel once preparing | Food is being cooked | Stricter for users |
| D9 | Confirmation id lasts 5 minutes, single use | Prevents stale or repeat orders | Slow users preview again |
| D10 | Total is items only | Brief mentions no fees or tax | Less realistic |
| D11 | Search ETA uses the quickest safe dish; cart ETA the slowest item | Prep time exists only on dishes | Search ETA can be optimistic |

## Still open

- Do the organisers allow the dataset in a public repo?

## Not in this phase

MCP server, Genie, evals script, live push tracking, past-order preferences, bonus features.
