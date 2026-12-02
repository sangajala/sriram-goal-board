# Goal Board

A personal goal tracker with AI agents and mind maps. Sign in, add your goals,
break each one into milestones, break each milestone into steps, and track
status as you go. Any item can also carry a mind map for sketching out the work
visually. Everything is stored in a local SQLite file on your own machine.

```
Goal  ──▶  Milestone  ──▶  Step (title · description · status)
  └─────────────┴──────────────┴──▶  optional mind map
```

## Quick start

```bash
./run.sh
```

Then open <http://127.0.0.1:8000> and create an account.

`run.sh` builds a `.venv` and installs dependencies on first run. To do it by
hand instead:

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
./.venv/bin/uvicorn app.main:app --reload
```

Python 3.10 or newer is required.

## Turning on the AI agents

The agents work without any setup, but offline they fall back to a generic
built-in template. To get real, goal-specific suggestions from Claude:

```bash
cp .env.example .env
# put your key in ANTHROPIC_API_KEY, then restart the server
```

The header shows **AI agents on** once a key is found. Every suggestion is
labelled either `Claude` or `offline template`, so you always know which you
are looking at.

### The three agents

| Agent | Where it lives | What it does |
|---|---|---|
| **Planner** | "Plan" in the goal's AI panel | Reads the goal and proposes milestones, each with its opening steps. If the goal already has a plan, it proposes milestones that extend it rather than repeating it. |
| **Breakdown** | "Suggest steps" on any milestone | Splits that one milestone into concrete steps, skipping anything already listed. |
| **Coach** | "Review" in the goal's AI panel | Reads the whole goal tree and returns where it stands, the specific risks, and up to three next actions. |

Nothing an agent proposes is saved until you accept it. The Planner and
Breakdown agents open a review dialog where you can untick anything you do not
want before adding it.

Agents ask Claude for a JSON object against a fixed schema
([`app/agents/registry.py`](app/agents/registry.py)), so a reply is always
parseable. If the API call fails for any reason — no key, no network, a
refusal — the request degrades to the offline planner instead of erroring.

## Mind maps

Every goal, milestone, and step has a **Map** button. It opens a canvas where
you lay the work out visually: nodes you can drag, rename, colour, and connect.
One map per item, saved on demand.

A new map is not blank. It is seeded from whatever the item already contains, so
opening a map on a goal gives you its milestones as branches with their steps
hanging off them, ready to rearrange. A step's map is seeded from its
description. Once saved, reopening loads your saved map rather than re-seeding.

| Action | How |
|---|---|
| Select a node | Click it |
| Move a node | Drag it |
| Rename | Double-click, or select and press **Rename** |
| Add below | Select a parent, then **+ Child** (or press `Tab`) |
| Add alongside | Select a node, then **+ Sibling** (or press `Enter`) |
| Unattached node | **+ Loose node** |
| Connect two nodes | Select one, press **Connect**, then click the other |
| Recolour | Select, then **Colour** to cycle |
| Delete a branch | Select, then **Delete branch** (or press `Delete`) - takes its descendants with it |
| Re-lay out | **Tidy up**, which arranges everything as a tree by depth |

Nothing is written until you press **Save**; closing with unsaved changes asks
first. A **Map ✓** button means that item already has a saved map. Deleting a
goal, milestone, or step deletes the maps beneath it.

The canvas is stored as one JSON document per item, validated on save: node
ids must be unique, every connection must join two existing nodes, and a map
is capped at 300 nodes and 600 connections.

## Configuration

All optional; see [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | _unset_ | Enables the Claude-backed agents. |
| `GOALBOARD_MODEL` | `claude-opus-5-5` | Model used by every agent. |
| `GOALBOARD_DATA_DIR` | `./data` | Holds the local SQLite file and the generated signing key. |
| `TURSO_DATABASE_URL` | _unset_ | Switches storage to a Turso (libSQL) database. Required to deploy. |
| `TURSO_AUTH_TOKEN` | _unset_ | Token for that database. |
| `GOALBOARD_SECRET_KEY` | generated | Signs session tokens. Generated locally; **required** with Turso or on a serverless host. |
| `GOALBOARD_TOKEN_TTL_HOURS` | `720` | Session lifetime. |
| `GOALBOARD_AUTO_INIT` | on locally, off for Turso | Create the schema at startup. |
| `PORT` | `8000` | Port for `run.sh`. |

## How it is put together

```
app/
  main.py            FastAPI app; serves the API and the UI
  config.py          env vars, backend selection, signing key
  db.py              schema plus the SQLite/libSQL adapter (rows, errors, transactions)
  security.py        PBKDF2 password hashing, HMAC-signed tokens
  schemas.py         request/response models
  deps.py            auth dependency and per-user ownership checks
  store.py           assembles a goal with its milestones and steps
  routers/
    auth.py          register · login · me
    board.py         CRUD for goals, milestones, steps
    agents.py        agent previews and the apply endpoints
  agents/
    client.py        one structured JSON request to the Messages API
    registry.py      the three agents: prompts and JSON schemas
    fallback.py      offline stand-ins used when Claude is unavailable
  routers/
    mindmaps.py      load, save, and delete a mind map for any item
web/
  index.html         app shell
  styles.css         light and dark theme
  app.js             the board and goal UI; no build step, no framework
  mindmap.js         the mind map editor (draggable SVG canvas)
scripts/
  init_db.py         one-off schema creation, local or remote
tests/               pytest suite over the HTTP API and the agent layer
vercel.json          function timeout and bundle exclusions
.python-version      Python version for the deploy
```

### Storage

Two interchangeable backends behind one adapter in [`app/db.py`](app/db.py):

* **local** (default) - a single SQLite file at `data/goalboard.db`, created on
  first run. Back up or reset the app by copying or deleting that one file.
* **remote** - a Turso (libSQL) database, used when `TURSO_DATABASE_URL` is
  set. Required for any cloud deploy; see [Deploying](#deploying).

The two drivers differ in ways that bite, so both are wrapped identically:
libSQL returns plain tuples with no `row_factory`, and reports a constraint
violation as a bare `ValueError` rather than `sqlite3.IntegrityError`. The
adapter normalises both, so the test suite exercises the same row and error
types that production uses.

Tables are `users`, `goals`, `milestones`, `steps`, `agent_runs`, and
`mind_maps`. Deleting
a goal removes its milestones and steps explicitly rather than relying on
`ON DELETE CASCADE`, because a remote server does not honour a client
connection's `PRAGMA foreign_keys`.

### Accounts

Passwords are hashed with PBKDF2-HMAC-SHA256 (240k iterations). Sessions are
HMAC-signed bearer tokens held in `localStorage`. Every query is scoped to the
signed-in user, so one account cannot read or change another's goals.

This is built to run on your own machine over loopback. Put it behind HTTPS and
review the session handling before exposing it to a network.

## Deploying

The app is ready for Vercel, but **it cannot run on a local SQLite file there.**
Serverless functions get a read-only filesystem apart from `/tmp`, which is
per-instance and wiped on cold start, so accounts and goals would vanish
without warning. The deploy therefore needs a hosted database. Turso is used
because it speaks libSQL, so the SQL stays identical to local development.

### 1. Create the database

```bash
brew install tursodatabase/tap/turso   # or: curl -sSfL https://get.tur.so/install.sh | bash
turso auth login
turso db create goal-board

turso db show goal-board --url          # -> libsql://goal-board-<org>.turso.io
turso db tokens create goal-board       # -> the auth token
```

### 2. Create the schema, once

```bash
TURSO_DATABASE_URL='libsql://goal-board-<org>.turso.io' \
TURSO_AUTH_TOKEN='<token>' \
GOALBOARD_SECRET_KEY='unused-for-this-command' \
./.venv/bin/python -m scripts.init_db
```

It prints the tables it created. Re-running it is harmless - and it is how you
pick up new tables, so **run it again after pulling a change that adds one**
(the `mind_maps` table, for instance). Only local SQLite creates tables
automatically at startup; `GOALBOARD_AUTO_INIT` is off for Turso.

### 3. Generate a session signing key

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'
```

This one matters: without a fixed `GOALBOARD_SECRET_KEY`, every function
instance signs sessions with a different key and people are logged out at
random. The app refuses to boot on a serverless host without it, rather than
failing quietly.

### 4. Deploy

```bash
vercel login
vercel link

vercel env add TURSO_DATABASE_URL production
vercel env add TURSO_AUTH_TOKEN production
vercel env add GOALBOARD_SECRET_KEY production
vercel env add ANTHROPIC_API_KEY production   # optional; agents go offline without it

vercel --prod
```

Then check the deploy picked the right backend:

```bash
curl https://<your-deployment>.vercel.app/api/health
# {"status":"ok","ai_enabled":true,"model":"claude-opus-5-5","storage":"turso"}
```

`"storage":"turso"` is the thing to look for. If it says `"sqlite"`, the
environment variables did not reach the function and data will not survive.

### What the config does

| File | Purpose |
|---|---|
| [`vercel.json`](vercel.json) | 120s function timeout (agent calls are slow) and excludes tests, `data/`, and `.venv` from the bundle |
| [`.python-version`](.python-version) | Pins Python 3.13 |
| [`requirements.txt`](requirements.txt) | Runtime dependencies only; test packages live in `requirements-dev.txt` |
| [`.vercelignore`](.vercelignore) | Keeps local data and the virtualenv out of the upload |

Vercel detects FastAPI from `requirements.txt` and uses `app/main.py` as the
entrypoint, since `main.py` inside `app/` is one of the locations it looks in.
If a build ever reports no entrypoint, make it explicit:

```toml
# pyproject.toml
[tool.vercel]
entrypoint = "app.main:app"
```

### Before you expose it publicly

Anyone who reaches the URL can register an account on your instance. There is
no invite gate, no email verification, and no rate limiting on the login
endpoint. For personal use, either keep the deploy private (Vercel
authentication on the project) or add a registration lock first.

Other hosts work too and are a better fit if you would rather keep plain
SQLite on a real disk: Fly.io or Railway with a mounted volume run the app
unchanged, with `GOALBOARD_DATA_DIR` pointed at the volume and no Turso needed.

## Tests

```bash
./.venv/bin/pip install -r requirements-dev.txt    # once; run.sh installs runtime deps only

./.venv/bin/python -m pytest tests -q                              # sqlite3 driver
GOALBOARD_TEST_BACKEND=libsql ./.venv/bin/python -m pytest tests -q  # libSQL driver
```

The suite covers the API end to end against a temporary database: auth,
the goal/milestone/step flow, progress maths, cascade deletes, cross-account
isolation, mind map save/load with its validation and cleanup rules, both agent
paths (Claude mocked and offline), and the exact request body sent to the
Messages API.

Run it both ways before deploying. The `libsql` run uses the same driver Turso
uses, against a local file, so it catches driver differences without needing a
hosted database.

## API

Interactive docs at <http://127.0.0.1:8000/docs> while the server is running.

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/auth/register` · `/api/auth/login` | Create a session |
| `GET` | `/api/auth/me` | Current user |
| `GET`/`POST` | `/api/goals` | List · create goals |
| `GET`/`PATCH`/`DELETE` | `/api/goals/{id}` | Read · update · delete a goal |
| `POST` | `/api/goals/{id}/milestones` | Add a milestone |
| `PATCH`/`DELETE` | `/api/milestones/{id}` | Update · delete a milestone |
| `POST` | `/api/milestones/{id}/steps` | Add a step |
| `PATCH`/`DELETE` | `/api/steps/{id}` | Update · delete a step |
| `GET` | `/api/agents/status` | Whether Claude is configured |
| `POST` | `/api/agents/plan` · `/api/agents/plan/apply` | Planner preview · accept |
| `POST` | `/api/agents/breakdown` · `/api/agents/breakdown/apply` | Breakdown preview · accept |
| `POST` | `/api/agents/coach` | Coach review |
| `GET` | `/api/mindmaps` | Every saved mind map, newest first |
| `GET` | `/api/mindmaps/{type}/{id}` | One item's map, or an empty canvas |
| `PUT` | `/api/mindmaps/{type}/{id}` | Save (create or replace) a map |
| `DELETE` | `/api/mindmaps/{type}/{id}` | Delete a map |

`PATCH` endpoints accept partial updates; fields you leave out keep their
current values. Status is one of `not_started`, `in_progress`, `blocked`,
`done`.

`{type}` in the mind map routes is `goal`, `milestone`, or `step`.
