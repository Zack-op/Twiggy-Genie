# Twiggy-Genie

## PostgreSQL data foundation

The current backend contains SQLAlchemy models for restaurants and dishes, one Alembic migration, and a JSON dataset importer. The Docker Compose service is named `db` and listens on `127.0.0.1:5433` on the host.

### Configure PostgreSQL

From the repository root, start the local PostgreSQL service:

```powershell
docker compose up -d --wait db
```

Ensure the repository-root `.env` file defines `DATABASE_URL` for the local PostgreSQL connection. The expected URL shape is:

```text
postgresql+psycopg2://<username>:<password>@127.0.0.1:5433/<database>
```

Use credentials matching the local Compose service. Keep `.env` out of version control; it is ignored by `.gitignore`. The application loads this file from the repository root, and an existing process environment variable takes precedence over the file.

### Install and use the data layer

Run these commands from `backend/` after setting `DATABASE_URL`:

```powershell
python -m pip install -r requirements.txt
python -m alembic history
python -m alembic current
python -m alembic upgrade head
python -m scripts.seed_data
```

`alembic history` lists available revisions, `alembic current` reports the database revision, and `alembic upgrade head` applies pending migrations. The current initial revision is `5cc035b9ba81`.

The initial migration has a downgrade path. Running `python -m alembic downgrade -1` from the current revision drops the restaurants and dishes tables, including their data. Do not use that command on data you need to keep.

The seed command reads `data/restaurants.json` and `data/dishes.json` from the repository root. It validates the expected record counts, duplicate IDs, and restaurant references, then upserts both datasets in one transaction.
