# Zoo Database & API

> A PostgreSQL database for a zoo — schema and integrity constraints, a Flask REST API with ACID transactions and concurrency control, and a data-analysis layer with query optimisation.

**Course:** Databases (Bases de Dados - BD) · IST · Year 2, Semester 2
**Tech:** PostgreSQL · Python · Flask · psycopg 3 · Jupyter · **Group project** (3 members)

## About

Full database project for a fictional zoo. It models zones, enclosures, species, animals,
tickets, sales, and access, then builds a working information system on top: a REST API for
selling tickets and voting on enclosures, plus an analytical layer over the collected data.
The complete write-up (design rationale, SQL, and results) is in
[`zoo-database.ipynb`](zoo-database.ipynb).

## Parts

### I — Database
- **Schema** — the `Zoo` relational schema in PostgreSQL, derived from the Entity-Association
  model agreed with the "client".
- **Integrity constraints** — business rules that the schema alone cannot express, enforced
  with triggers and constraints (e.g. RI-4, referenced by the API's error handling).
- **Population** — realistic seed data (`data/*.sql`): `zona`, `recinto`, `especie`,
  `animal`, `bilhete`, `venda`, `acesso`.

### II — Information system (`app/`)
A RESTful Flask service ([`app/app.py`](app/app.py)) exposing:

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET`  | `/zona/<zona>/` | Enclosures of a zone, each with a nested JSON list of its species and animal counts, aggregated in-database with `json_agg` (`LEFT JOIN` keeps empty enclosures). |
| `POST/PUT` | `/recinto/<recinto>/voto/<bilhete>/` | Registers a ticket's vote for an enclosure, locking the ticket row (`FOR UPDATE`) to serialise concurrent votes and prevent double-counting. |
| `POST/PUT` | `/venda/` | Executes a multi-ticket sale inside an ACID transaction, rolling back on any constraint/trigger violation. |

Key properties: **parameterised queries** (no SQL injection), **ACID transactions** for
multi-statement writes, **row-level locking** for concurrency, connection pooling, and
rate limiting.

### III — Data analysis
- **Data engineering** — preparing/transforming the data for analysis.
- **Queries** — analytical SQL over the zoo data.
- **Indexes** — measuring and optimising query plans (`EXPLAIN`), justifying index choices.

## Concepts applied

- Relational modelling from an Entity-Association diagram
- Integrity constraints via triggers vs. declarative constraints
- Transactions, isolation, and row-level locking (`FOR UPDATE`)
- REST API design over a relational backend
- SQL-injection prevention through parameterised queries
- In-database JSON aggregation (`json_agg`)
- Query optimisation and index tuning with `EXPLAIN`

## Running the app

The API expects a PostgreSQL instance with the `Zoo` schema loaded (Part I) and the seed
data from `data/`. Configure the connection via the `DATABASE_URL` environment variable.

```bash
cd app
uv venv && source .venv/bin/activate
uv pip install --requirement requirements.txt
export DATABASE_URL="postgres://user:pass@localhost/zoo"
flask --app app run
```

A `Dockerfile` and `fly.toml` are included for containerised deployment (the project template
targets Fly.io). See [`app/README.md`](app/README.md) for the template's own instructions.
